"""Unit tests for VLMClient JPEG <=170KB encoding and transient 503/429 backoff retry."""

import base64
from pathlib import Path

from PIL import Image
from pydantic import BaseModel

from shelf_aware.ai.vlm_client import VLMClient, encode_vlm_jpeg_data_uri, is_retryable_api_error


class DummySchema(BaseModel):
    ok: bool


class Transient503Error(RuntimeError):
    status_code = 503


def test_encode_vlm_jpeg_data_uri_outputs_jpeg_under_limit(tmp_path: Path):
    # Create a noisy 1280x960 WebP image that would be large at high quality
    img = Image.effect_noise((1280, 960), 64).convert("RGB")
    webp_path = tmp_path / "noisy.webp"
    img.save(webp_path, format="WEBP", quality=90)

    uri = encode_vlm_jpeg_data_uri(webp_path, max_bytes=170_000)
    assert uri.startswith("data:image/jpeg;base64,")
    raw_jpeg = base64.b64decode(uri.split(",", 1)[1])
    assert raw_jpeg[:2] == b"\xff\xd8"  # JPEG magic bytes
    assert len(raw_jpeg) <= 170_000


def test_vlm_client_retries_503_before_succeeding(tmp_path: Path, monkeypatch):
    img_path = tmp_path / "shelf.webp"
    Image.new("RGB", (320, 240), color=(120, 140, 160)).save(img_path, format="WEBP")

    monkeypatch.setattr("shelf_aware.ai.vlm_client.settings.VLM_API_KEY", "nvapi-test")
    monkeypatch.setattr("shelf_aware.ai.vlm_client.settings.VLM_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
    monkeypatch.setattr("shelf_aware.ai.vlm_client.settings.VLM_FALLBACK_API_KEY", "")

    client = VLMClient(dao=None, retry_backoff_sec=(0.0, 0.0, 0.0))
    calls = {"n": 0}

    def fake_call_provider(*, api_base, api_key, model, messages, max_tokens):
        calls["n"] += 1
        # Verify JPEG data URI is sent
        content = messages[0]["content"]
        assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        if calls["n"] < 3:
            raise Transient503Error("Error code: 503 - {'error': {'message': 'content safety screening is temporarily unavailable'}}")
        return '{"ok": true}'

    client._call_provider = fake_call_provider  # type: ignore[method-assign]
    result, model_used = client.generate_structured(prompt="test", image_path=img_path, schema=DummySchema)
    assert result.ok is True
    assert model_used == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert calls["n"] == 3


def test_is_retryable_api_error():
    assert is_retryable_api_error(Transient503Error("503")) is True
    assert is_retryable_api_error(RuntimeError("content safety screening is temporarily unavailable")) is True
    assert is_retryable_api_error(ValueError("invalid api key 401")) is False
