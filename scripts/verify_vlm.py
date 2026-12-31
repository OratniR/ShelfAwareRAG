"""Phase 0 smoke test & VLM catalog verification script.

Usage:
    uv run python scripts/verify_vlm.py
    uv run python scripts/verify_vlm.py --probe-image path/to/shelf.jpg
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shelf_aware.config import settings

VISION_KEYWORDS = ("vision", "-vl", "vl-", "kimi", "gemma-3", "gemma-4", "omni", "phi-3", "phi-4", "pixtral")
EXCLUDED_KEYWORDS = ("embed", "guard", "decision", "rerank", "reward")


def is_vision_candidate(model_id: str) -> bool:
    low = model_id.lower()
    if any(x in low for x in EXCLUDED_KEYWORDS):
        return False
    return any(k in low for k in VISION_KEYWORDS)


def list_vlm_models(api_base: str, api_key: str) -> list[str]:
    url = f"{api_base.rstrip('/')}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    resp = httpx.get(url, headers=headers, timeout=15.0)
    resp.raise_for_status()
    payload = resp.json()
    return [m["id"] for m in payload.get("data", []) if isinstance(m, dict) and "id" in m]


def pick_best_model(available: list[str], candidates: list[str]) -> str | None:
    avail_set = set(available)
    for cand in candidates:
        if cand in avail_set:
            return cand
    for mid in available:
        if is_vision_candidate(mid):
            return mid
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify free VLM catalog & optional vision probe.")
    parser.add_argument("--api-base", default=settings.VLM_API_BASE)
    parser.add_argument("--api-key", default=settings.VLM_API_KEY)
    parser.add_argument("--probe-image", type=Path, default=None)
    args = parser.parse_args()

    print(f"Fetching models from {args.api_base} ...")
    models = list_vlm_models(args.api_base, args.api_key)
    vision_models = [m for m in models if is_vision_candidate(m)]
    print(f"Total models: {len(models)} | Vision-like candidates: {len(vision_models)}")
    for m in vision_models[:30]:
        marker = " [PRIORITY]" if m in settings.VLM_MODEL_CANDIDATES else ""
        print(f"  - {m}{marker}")

    selected = pick_best_model(models, settings.VLM_MODEL_CANDIDATES)
    print(f"\nRecommended active model: {selected}")

    if args.probe_image:
        if not args.api_key:
            print("ERROR: VLM_API_KEY is required for --probe-image", file=sys.stderr)
            return 1
        if not selected:
            print("ERROR: No vision model available to probe", file=sys.stderr)
            return 1
        raw = args.probe_image.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        url = f"{args.api_base.rstrip('/')}/chat/completions"
        body = {
            "model": selected,
            "temperature": 0.0,
            "max_tokens": 512,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": '画像に写っている物を最大5つJSONのみで返してください: {"items":[{"name":"品名"}]}',
                        },
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }
            ],
        }
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {args.api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=settings.VLM_TIMEOUT_SEC,
        )
        resp.raise_for_status()
        print("\nProbe response:")
        print(json.dumps(resp.json()["choices"][0]["message"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
