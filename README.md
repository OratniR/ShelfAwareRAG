# ShelfAware v2.0 — Home Digital Twin & Visual Inventory System

[日本語 (README.jp.md)](./README.jp.md) | [English (README.en.md)](./README.en.md)

**ShelfAware v2.0** is a **mobile-first, self-hosted (\$0 personal operating cost) Home Digital Twin & Visual Inventory System** designed to answer *"Where did I put that?"* visually in seconds.

Building on v1.0's Siri voice & iOS Shortcuts workflow, v2.0 adds **floor-plan-to-2D/3D Digital Twin creation**, **photo-based multi-item & expiry OCR registration**, **manual pin & handwritten opaque-box labeling**, and an **ultra-lightweight out-of-home inventory mode** — all inside a single installable Mobile PWA.

> 日本語の詳しいドキュメントは [README.jp.md](./README.jp.md) をご覧ください。
> Full English documentation is available in [README.en.md](./README.en.md).

---

## Highlights

- **🗺️ Floor Plan → 2D/3D Digital Twin**: Import a floor plan (image/PDF), refine rooms & furniture in a touch-friendly 2D trace editor (`react-konva`), and explore your home in 3D (`Three.js` / React Three Fiber).
- **📷 Photo Registration + Privacy First**: Snap a shelf/fridge photo for automatic multi-item bounding boxes & expiry OCR via free VLM APIs (NVIDIA NIM default), with **100% EXIF/GPS stripping**, pre-upload redaction masks, **🔒 Local-Only mode**, and handwritten labels for opaque storage boxes.
- **🔍 Visual Search (3D → Photo Pin)**: Hybrid search (1–2 char CJK lexical + SQLite FTS5 `trigram` + local ONNX `multilingual-e5-small` RRF) highlights the exact furniture & shelf tier in 3D and zooms to the glowing pin on the real shelf photo.
- **🏠 Home Wi-Fi 3D / 🛒 Out-of-Home Lightweight PWA**: Unified **Tailscale HTTPS** (`Caddy` + `tailscaled.sock`) with lazy-loaded 3D/2D chunks (`First Load JS ~115 kB`) for instant grocery & expiry checks away from home.
- **🗣️ Full v1.0 Compatibility**: Preserves local SLM (`llama-server`), Siri `POST /dispatch` (`add` / `move` / `query` / `delete`), food shelf-life estimation, daily online SQLite backups, Notion shopping list sync, and lossless v1 DB migration.

---

## Quick Start

```bash
cp env.sample .env
# Set TS_DOMAIN, VLM_API_KEY (free at build.nvidia.com), and MODEL_FILENAME in .env
docker compose up -d --build
```

For full setup, architecture diagrams, Tailscale HTTPS configuration, and test commands, see:
- **日本語**: [README.jp.md](./README.jp.md)
- **English**: [README.en.md](./README.en.md)
