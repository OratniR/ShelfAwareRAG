# ShelfAware v2.0 — Home Digital Twin & Visual Inventory System

**English (README.en.md)** | [日本語 (README.jp.md)](./README.jp.md)

**ShelfAware v2.0** is a **mobile-first, self-hosted (\$0 personal operating cost) Home Digital Twin & Visual Inventory System** designed to answer *"Where did I put that?"* visually in seconds.

Building on v1.0's Siri voice & iOS Shortcuts workflow, v2.0 adds **floor-plan-to-2D/3D Digital Twin creation**, **photo-based multi-item & expiry OCR registration**, **manual pin & handwritten opaque-box labeling**, and an **ultra-lightweight out-of-home inventory mode** — all inside a single installable Mobile PWA.

---

## Key Features

- **🗺️ Floor Plan Import & 2D / 3D Digital Twin**
  - Upload a floor plan image or PDF; a free Vision-Language Model (VLM) extracts room polygons and built-in fixtures.
  - Fine-tune rooms and drag furniture stamps over a semi-transparent trace of your original floor plan in the **2D Touch Editor (`react-konva`)**, then toggle seamlessly to an interactive **3D Isometric Dollhouse (`Three.js` / React Three Fiber)** with cutaway walls.
- **📷 Photo-Based Item Registration & Human-in-the-Loop Annotation**
  - Snap a photo of a shelf, fridge, or drawer to automatically predict the storage compartment (`Room > Furniture > Shelf`), detect multiple item bounding boxes, group duplicate quantities, and OCR printed expiration dates (distinguishing Japanese *best-before* vs *use-by* dates).
  - Includes a **pre-upload black-box privacy redaction tool**, a **🔒 Local-Only (zero cloud upload)** mode for sensitive items, tap-to-add manual pins, and **handwritten zone/label annotations** for opaque storage boxes (e.g., *"Winter Cables Box"*).
- **🔍 Visual Search: Macro (3D Space) → Micro (Real Photo Pin)**
  - Hybrid search combining fast 1–2 character Japanese/CJK lexical matching, SQLite FTS5 `trigram`, and local ONNX dense vector embeddings via **Reciprocal Rank Fusion (RRF, `k=60`)**.
  - Selecting a result highlights the target furniture and exact **shelf height tier** in 3D, and opens the real shelf photo with a glowing bounding box / pin pointing right at the item.
- **🏠 Home Wi-Fi Full 3D & 🛒 Out-of-Home Lightweight Mode (Unified Tailscale HTTPS)**
  - Served over a single trusted **Tailscale HTTPS** origin (`https://<machine>.<tailnet>.ts.net`), enabling iOS Safari PWA Service Worker caching and camera access both at home (LAN Direct P2P) and away on 4G/5G.
  - Heavy 3D/2D libraries (`three`, `konva`) are strictly lazy-loaded (`First Load JS ~115 kB`), allowing instant out-of-home grocery & expiry checks with quantity steppers and Notion shopping list sync.
- **🗣️ Full Siri / Shortcuts Compatibility & Local Shelf-Life Pipeline**
  - Keeps the `POST /dispatch` contract (`add`, `move`, `query`, `delete`) powered by your local SLM (`llama-server`) at \$0 cost.
  - Retains food shelf-life auto-estimation (Brave Search + Local SLM), daily 03:00 JST backfill, daily 03:30 JST online SQLite backups, and two-way Notion shopping list sync.

---

## System Architecture (2-Tier \$0 Hybrid AI)

```mermaid
flowchart TD
    subgraph Client["Smartphone / iPhone (Tailscale)"]
        PWA["📱 Mobile PWA (Next.js 15)\nHome: Full 2D/3D | Away: Lightweight Inventory"]
        SIRI["🗣️ Siri & iOS Shortcuts\nPOST /dispatch"]
    end

    subgraph Pi["Raspberry Pi 5 (8GB RAM / Docker)"]
        TSD["🔐 Host tailscaled.sock"]
        CADDY["🔒 Caddy 2.9 (Auto *.ts.net TLS)"]
        WEB["🌐 web (Next.js Standalone)"]
        API["🚀 rag-api (FastAPI + ONNX e5-small)"]
        SLM["🧠 llm-server (llama.cpp GGUF)"]
        DB[("🗄️ SQLite WAL\nSpatial + Items + FTS5 + Vectors")]
        MEDIA[("🖼️ EXIF-Stripped WebP & Daily Backups")]
    end

    subgraph FreeAPIs["Free Cloud APIs (On-Demand Only)"]
        VLM["👁️ Free VLM (NVIDIA NIM Default)\nAsync vision jobs only"]
        BRAVE["🦁 Brave Search API"]
        NOTION["📝 Notion API"]
    end

    PWA & SIRI --> CADDY
    TSD -. "TLS Certs" .-> CADDY
    CADDY --> WEB & API
    API <--> DB & MEDIA
    API -- "Lightweight text tasks (100% Local \$0)" --> SLM
    API -- "EXIF/GPS-stripped 1280px WebP only (\$0)" --> VLM
    API --> BRAVE & NOTION
```

### Tech Stack

| Layer | Technology | Highlights |
| --- | --- | --- |
| **Frontend (PWA)** | Next.js 15 (Standalone), React 18, TypeScript, Tailwind CSS, Zustand | Mobile thumb-friendly UI, Service Worker App Shell cache, RTT-adaptive mode |
| **2D / 3D Canvas** | `react-konva` / Three.js (`@react-three/fiber`, `@react-three/drei`) | Dynamically chunked (`next/dynamic`, `ssr: false`); 0 bytes in entry bundle |
| **Backend API** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, APScheduler | Async `202 Accepted` VLM jobs with SHA-256 deduplication & optimistic locking |
| **Local SLM (\$0)** | `llama.cpp` (`llama-server`, Gemma 2 2B GGUF, etc.) | Siri intent classification, food detection, shelf-life extraction, daily backfill |
| **Local Embeddings (\$0)** | `onnxruntime` + `tokenizers` (`Xenova/multilingual-e5-small` INT8) | Zero PyTorch dependency (~120 MB), enforced E5 `query:`/`passage:` prefixes |
| **Cloud Free VLM (\$0)** | OpenAI-compatible router (Default: **NVIDIA NIM**, Optional: OpenRouter `:free`) | 24h cached `/v1/models` auto-selection, `temperature=0`, 1 self-correction retry |
| **Media & Privacy** | `Pillow`, `pillow-heif`, `pypdfium2` | HEIC & PDF decoding, **100% physical EXIF/GPS/XMP stripping**, WebP derivatives |
| **Database & Search** | SQLite (WAL) + 1–2 char lexical scan + FTS5 (`trigram`) + NumPy RRF | Single-file DB (ChromaDB retired), automated 03:30 JST online backups |
| **Reverse Proxy** | Caddy 2.9 + Host `tailscaled.sock` | Zero port-forwarding; trusted Let's Encrypt HTTPS at home and away |

---

## Quick Start (Raspberry Pi 5 + Tailscale)

### 1. Clone & Configure Environment

```bash
git clone <your-repo-url>
cd ShelfAwareRAG
cp env.sample .env
```

Edit `.env` (see [env.sample](./env.sample) for all knobs):
- `TS_DOMAIN`: Your Tailscale machine FQDN (e.g. `raspberrypi.your-tailnet.ts.net`)
- `VLM_API_KEY`: Free `nvapi-...` key from [build.nvidia.com](https://build.nvidia.com) (no credit card required; SMS verification required)
- `MODEL_FILENAME`: GGUF model filename inside `./data/models/` (e.g. `gemma-2-2b-jpn-it-Q4_K_M.gguf`)
- *(Optional)* `BRAVE_API_KEY`, `NOTION_API_KEY`, `NOTION_DATASOURCE_ID`, `LANGFUSE_*`, `VLM_FALLBACK_*`

### 2. Enable Tailscale HTTPS Certificates (One-Time Setup)

1. In the Tailscale Admin Console (**DNS** tab), enable **MagicDNS** and **HTTPS Certificates**.
2. On your Raspberry Pi host, permit Caddy to request TLS certs over `tailscaled.sock`:
   ```bash
   echo 'TS_PERMIT_CERT_UID=0' | sudo tee -a /etc/default/tailscaled
   sudo systemctl restart tailscaled
   ```

### 3. Verify Active Free Vision Models on NVIDIA NIM (Optional)

```bash
uv run python scripts/verify_vlm.py
```
Leaving `VLM_MODEL=auto` automatically selects the highest-priority active vision model from the live catalog (`nvidia/nemotron-3.5-super-vl-120b-a12b`, `google/gemma-3-12b-it`, `moonshotai/kimi-k3.1-pro`, etc.).

### 4. Build & Launch

```bash
docker compose up -d --build
```

- **Mobile PWA**: Open `https://<TS_DOMAIN>` in iPhone Safari and tap **Share → Add to Home Screen**.
- **Siri Shortcuts**: Existing shortcuts posting to `http://<pi-ip>:8000/dispatch` (or `https://<TS_DOMAIN>/dispatch`) continue to work out of the box.

> [!TIP]
> **Storage Recommendation**: For long-term Raspberry Pi 5 reliability, mount `./data` (SQLite WAL, WebP media, and daily backups) on a USB 3.0 SSD or M.2 NVMe HAT instead of a microSD card.

---

## Migration & Operations

- **Lossless v1.0 → v2.0 Migration**: On first boot with an existing v1 `data/inventory.db`, ShelfAware automatically creates an online backup in `data/backups/inventory_v1_pre_migration_*.db` and migrates every item (preserving expiry dates, statuses, and timestamps) into the UUID-backed v2 schema.
- **Automated Daily Schedules**:
  - `03:00 JST`: Shelf-life backfill for unprocessed/failed food items (up to 5/day).
  - `03:30 JST`: Online SQLite backup with 7 daily + 4 weekly retention rotation.
- **Privacy Controls**:
  - Every uploaded photo is re-encoded from raw pixels to strip 100% of EXIF, GPS, and XMP metadata before storage or VLM transmission.
  - Sensitive drawers/documents can be registered with **🔒 Local-Only Mode (zero cloud upload)** or masked with the pre-upload black-box redaction tool.

---

## Development & Testing

```bash
# Backend unit, migration, hybrid search, and /dispatch contract tests (73 tests)
uv run pytest tests/unit/ -v

# Python linter
uv run ruff check src/ tests/unit/ scripts/verify_vlm.py

# Frontend typecheck & standalone production build
cd web && npm run typecheck && npm run build

# Local SLM food classification benchmark
docker compose run --rm benchmark
```
