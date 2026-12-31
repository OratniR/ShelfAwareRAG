# ShelfAware v2.0 — 自宅デジタルツイン ＆ 視覚在庫検索システム

[English (README.en.md)](./README.en.md) | **日本語 (README.jp.md)**

**ShelfAware v2.0** は、「あれ、どこにしまったっけ？」を視覚的に一発で解決する、**スマホ特化・自宅セルフホスト型（ランニングコスト 0 円）のホームデジタルツイン ＆ 在庫・賞味期限管理システム**です。

従来の Siri 音声入力・ショートカット入力（v1.0）に加え、**間取り図からの 2D/3D デジタルツイン構築**、**スマホ写真による複数アイテム位置・印字賞味期限の一括登録**、**不透明な収納箱への手書きラベル加筆**、そして **外出先からの超軽量在庫チェック** を 1 つのモバイル PWA に統合しました。

---

## 主な機能

- **🗺️ 間取り図からの 2D/3D デジタルツイン生成＆タッチ編集**
  - 家の間取り図（画像・PDF）を読み込むと無料 VLM が部屋・設備を自動抽出。
  - 2D エディタ（`react-konva`）上で元図面を半透明で透かしながら部屋・家具をドラッグ調整でき、ワンタップで **3D アイソメ空間ビュー（Three.js / React Three Fiber）** に自動立体化されます。
- **📷 写真撮影による家具・物の位置登録 ＆ ヒューマン・イン・ザ・ループ加筆**
  - 棚・冷蔵庫・引き出しの中を撮影すると、無料 VLM が保管場所（部屋＞家具＞棚段）の推定・複数アイテムの枠（BBox）検出・パッケージ印字の賞味/消費期限 OCR を一括実行。
  - 撮影画面上で **ドラッグ黒塗りマスク** や **「🔒 ローカルのみ（クラウド非送信）」** モードを選択でき、写真タップによるピン追加や、不透明な収納箱への **手書きゾーン枠＆検索ラベル加筆**（「冬物ケーブル箱」等）も可能です。
- **🔍 マクロ（3D 空間）→ ミクロ（実写ピン）の視覚検索**
  - 1〜2 文字の短い日本語品名（「塩」「酢」「醤油」「味噌」）から見た目特徴（「赤いキャップ」）、手書き箱ラベル、カメラ画像までハイブリッド検索（1〜2文字正規化スキャン ＋ SQLite FTS5 `trigram` ＋ ローカル ONNX ベクトル RRF）。
  - 検索結果を選ぶと 3D 空間上で該当する家具・**棚の高さ段**が発光し、実写スナップショット上の光る枠・ピンで正確な位置を確認できます。
- **🏠 宅内 Wi-Fi フル 3D ／ 🛒 外出先 超軽量モード（Tailscale HTTPS 統一）**
  - **Tailscale** 経由の単一正規 HTTPS オリジン（`https://<machine>.<tailnet>.ts.net`）により、自宅 Wi-Fi（LAN Direct P2P）でも外出先（4G/5G）でも iOS Safari / ホーム画面追加 PWA でカメラ・Service Worker が完全動作。
  - 3D/2D エンジンは完全遅延ロード分離（初期 First Load JS 約 **115 kB**）。外出先からは瞬時に **在庫・消費/賞味期限チェック＆数量ステッパー（Notion 買い物リスト連動）** が使えます。
- **🗣️ Siri / iOS ショートカット完全互換 ＆ 賞味期限自動推定**
  - 既存の `POST /dispatch`（`add` / `move` / `query` / `delete`）をローカル SLM（`llama-server`）で 0 円・高速実行。
  - 食品の賞味期限自動推定（Brave Search ＋ ローカル SLM）、日次バックフィル（毎日 03:00 JST）、日次オンライン SQLite バックアップ（毎日 03:30 JST）、Notion 買い物リスト自動同期をすべて継承しています。

---

## システムアーキテクチャ（2階層AIハイブリッド・\$0 運用）

```mermaid
flowchart TD
    subgraph Client["Smartphone / iPhone (Tailscale)"]
        PWA["📱 Mobile PWA (Next.js 15)\n宅内: 2D/3Dフル / 外出: 軽量在庫チェック"]
        SIRI["🗣️ Siri & iOS Shortcuts\nPOST /dispatch"]
    end

    subgraph Pi["Raspberry Pi 5 (8GB RAM / Docker)"]
        TSD["🔐 Host tailscaled.sock"]
        CADDY["🔒 Caddy 2.9 (Auto *.ts.net TLS)"]
        WEB["🌐 web (Next.js Standalone)"]
        API["🚀 rag-api (FastAPI + ONNX e5-small)"]
        SLM["🧠 llm-server (llama.cpp GGUF)"]
        DB[("🗄️ SQLite WAL\nSpatial + Items + FTS5 + Vectors")]
        MEDIA[("🖼️ EXIF除去済 WebP ＆ 日次Backup")]
    end

    subgraph FreeAPIs["無料クラウド API (必要時のみ)"]
        VLM["👁️ Free VLM (NVIDIA NIM 既定)\n間取り図・棚写真解析のみ非同期送信"]
        BRAVE["🦁 Brave Search API"]
        NOTION["📝 Notion API"]
    end

    PWA & SIRI --> CADDY
    TSD -. "TLS証明書" .-> CADDY
    CADDY --> WEB & API
    API <--> DB & MEDIA
    API -- "軽量テキスト処理 (常時ローカル \$0)" --> SLM
    API -- "EXIF/GPS除去済 1280px WebP のみ (\$0)" --> VLM
    API --> BRAVE & NOTION
```

### 採用技術スタック

| レイヤー | 技術スタック | 役割・特徴 |
| --- | --- | --- |
| **Frontend (PWA)** | Next.js 15 (Standalone), React 18, TypeScript, Tailwind CSS, Zustand | モバイル親指操作 UI、Service Worker App Shell キャッシュ、RTT 適応モード |
| **2D / 3D 空間** | `react-konva` / Three.js (`@react-three/fiber`, `@react-three/drei`) | `next/dynamic` で完全遅延分離（外出先の初期読込では 0 バイト） |
| **Backend API** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, APScheduler | 非同期 VLM ジョブ（`202 Accepted` ＋ SHA-256 重複排除）、楽観ロック |
| **Local SLM（\$0）** | `llama.cpp` (`llama-server`, Gemma 2 2B 日本語 GGUF 等) | Siri 意図分類・応答、食品判定、賞味期限抽出、日次バックフィル |
| **Local Embedding（\$0）** | `onnxruntime` + `tokenizers` (`Xenova/multilingual-e5-small` INT8) | PyTorch 不要・約 120MB、`query:`/`passage:` プレフィックス強制 |
| **Cloud Free VLM（\$0）** | OpenAI 互換マルチプロバイダ（既定: **NVIDIA NIM**、任意: OpenRouter `:free`） | `/v1/models` 24h キャッシュ自動選定、`temperature=0`、1回自己修正リトライ |
| **画像＆プライバシー** | `Pillow`, `pillow-heif`, `pypdfium2` | HEIC / PDF 対応、**EXIF / GPS / XMP 完全物理除去**、WebP 4段階生成 |
| **Database & Search** | SQLite (WAL) + 1〜2文字正規化スキャン + FTS5 (`trigram`) + NumPy RRF | ChromaDB を廃止し単一ファイル化、毎日 03:30 JST オンライン自動バックアップ |
| **Reverse Proxy** | Caddy 2.9 + Host `tailscaled.sock` | ポート開放不要で宅内・外出共通の正規 HTTPS を提供 |

---

## セットアップガイド（Raspberry Pi 5 + Tailscale）

### 1. リポジトリ取得と環境変数設定

```bash
git clone <your-repo-url>
cd ShelfAwareRAG
cp env.sample .env
```

`.env` を開き、以下を設定してください（詳細は [env.sample](./env.sample) を参照）：
- `TS_DOMAIN`: Tailscale のマシン FQDN（例: `raspberrypi.your-tailnet.ts.net`）
- `VLM_API_KEY`: [build.nvidia.com](https://build.nvidia.com) で無料発行した `nvapi-...` キー（クレカ不要・要 SMS 認証）
- `MODEL_FILENAME`: `./data/models/` に配置した GGUF モデルファイル名（例: `gemma-2-2b-jpn-it-Q4_K_M.gguf`）
- （任意）`BRAVE_API_KEY`, `NOTION_API_KEY`, `NOTION_DATASOURCE_ID`, `LANGFUSE_*`, `VLM_FALLBACK_*`

### 2. Tailscale HTTPS 証明書の有効化（初回のみ）

1. Tailscale Admin Console の **DNS** タブで **MagicDNS** と **HTTPS Certificates** を有効化します。
2. Raspberry Pi ホスト側で Caddy コンテナから `tailscaled.sock` 経由で証明書を取得できるよう設定します：
   ```bash
   echo 'TS_PERMIT_CERT_UID=0' | sudo tee -a /etc/default/tailscaled
   sudo systemctl restart tailscaled
   ```

### 3. NVIDIA NIM の稼働中 Vision モデル確認（任意）

```bash
uv run python scripts/verify_vlm.py
```
`VLM_MODEL=auto` のままにしておけば、稼働中の優先 Vision モデル（`nvidia/nemotron-3.5-super-vl-120b-a12b`, `google/gemma-3-12b-it`, `moonshotai/kimi-k3.1-pro` 等）が自動選択されます。

### 4. コンテナビルド ＆ 起動

```bash
docker compose up -d --build
```

- **スマホ PWA**：iPhone の Safari で `https://<TS_DOMAIN>` を開き、共有メニューから **「ホーム画面に追加」** してください。
- **Siri ショートカット**：既存の `POST http://<pi-ip>:8000/dispatch`（または `https://<TS_DOMAIN>/dispatch`）がそのまま動作します。

> [!TIP]
> **SD カード保護の推奨**：Raspberry Pi 5 で長期運用する場合、SQLite WAL と写真 WebP を保存する `./data` ディレクトリは USB 3.0 SSD または M.2 NVMe HAT 上に配置することを推奨します。

---

## 使い方ガイド（`https://<TS_DOMAIN>` を開いてからの手順）

### Step 1: スマホで開く ＆ ホーム画面に追加
1. Tailscale が ON になった iPhone の Safari で `https://<TS_DOMAIN>` を開きます。
2. 共有ボタン → **「ホーム画面に追加」** をタップすると、アドレスバー無しのネイティブアプリ風 PWA として起動できるようになります。
3. 画面下部のタブで **`📦 在庫・期限`** / **`🔍 視覚検索`** / **`📷 写真登録`** / **`🏠 空間マップ`** / **`⚙️ 設定`** を切り替えられます。

### Step 2: 家の図面（間取り図）を読み込む
1. 下部タブの **`🏠 空間マップ`** を開きます。
2. 画面上部の **`図面読込`** ボタンをタップし、自宅の間取り図（PNG / JPEG / HEIC 画像、または PDF）を選択します。
3. `VLM_API_KEY` を設定している場合、無料 VLM が部屋形状を自動抽出して 2D マップ上に展開します（未設定の場合や手動で作りたい場合は、元図面が背景トレース画像として表示されるので、上部の **`＋ 部屋`** ボタンで部屋を追加できます）。

### Step 3: 2D エディタで部屋・家具を配置して 3D 化する
1. 左上の切替トグルが **`2D編集`** になっていることを確認します。
2. ツールバーの **`図面透過`** スライダーを動かすと、背後に敷いた間取り図の濃さを調整しながら位置合わせできます。
3. 部屋をドラッグして位置を調整し、家具を置きたい部屋をタップして選択します。
4. ツールバーの家具ボタン（**`＋冷蔵庫`** / **`＋棚・ラック`** / **`＋引き出し`** / **`＋クローゼット`** / **`＋デスク`** / **`＋収納箱`**）をタップすると、選択中の部屋に家具が配置されます。
   - 家具はドラッグで自由な位置へ移動でき、保存時に種類ごとの棚段・引き出し（例：冷蔵庫なら冷蔵室上段・下段・ドアポケット・野菜室・冷凍室）が自動作成されます。
5. 配置が終わったら右上の緑色の **`保存`** ボタンをタップします。
6. 左上の **`3D空間`** をタップすると、配置した部屋と家具がそのまま 3D アイソメ空間として立体表示され、指で回転・ズームして俯瞰できます。

### Step 4: 写真を撮って物の位置を登録 ＆ 手動加筆する
1. 下部中央の青い **`📷 写真登録`** ボタンをタップします（または 2D/3D マップ上で家具をタップし、下部シートの **`撮影登録`** から入ると部屋・家具が事前選択されます）。
2. **`✨ AI自動認識（無料VLM）`**（複数アイテムの枠と印字期限を自動検出）または **`🔒 ローカルのみ（非送信）`**（貴重品・書類向け、クラウド通信ゼロ）を選び、**`📷 カメラで撮影 / 写真を選択`** をタップします。
3. **送信前プライバシー確認画面**：郵便物の宛名や処方薬など写り込んだ部分を隠したい場合は、写真上をドラッグすると黒塗りマスクを掛けてから送信できます。
4. **確認・修正・加筆画面**：
   - 上部のプルダウンで **`部屋 / 家具 / 棚段`** を確認・変更します。
   - AI が検出したアイテム名・数量・賞味/消費期限を編集したり、不要な検出をゴミ箱ボタンで削除できます。
   - AI が見落とした物がある場合は **`＋ タップでピン追加`** を選んで写真上をタップすると手動でピンを追加できます。
   - 中身が見えない不透明な収納箱がある場合は **`🏷️ ドラッグで箱ラベル加筆`** に切り替え、箱をドラッグで囲んでラベル（例：「冬物ケーブル箱」「確定申告書類」）を書き込むと、そのラベルも検索対象になります。
5. 最下部の **`この内容でデジタルツインに保存`** をタップして完了です。

### Step 5: 視覚的に検索する ＆ 外出先から在庫チェックする
- **視覚検索（`🔍 視覚検索` タブ）**：
  - 「塩」「醤油」などの 1〜2 文字、見た目特徴（「赤いキャップ」）、手書きの箱ラベルで検索するか、右のカメラボタンから手元の物を撮って検索できます。
  - ヒットカードの **`🏠 2D/3D空間で場所を見る`** を押すと、3D マップ上で該当する家具と**棚の高さ段**が発光ハイライトされ、下部シートに実写ピンが表示されます。**`📷 実写ピン表示`** を押せばその場で写真上の光る枠を確認できます。
- **外出先での在庫・期限チェック（`📦 在庫・期限` タブ）**：
  - 4G/5G 回線（Tailscale 経由）で開くと自動的に軽量な在庫一覧が開き、消費期限（赤）・賞味期限（橙）のアラート確認、`[-][+]` による数量更新、ゴミ箱ボタンでの使い切り（Notion 買い物リストへ自動追加）が素早く行えます。

---

## v1.0 からの移行・運用メモ

- **既存 SQLite（`data/inventory.db`）の自動無損失移行**：v1.0 の DB を置いたまま v2.0 を初回起動すると、自動で `data/backups/inventory_v1_pre_migration_*.db` にオンラインバックアップを取得した後、全レコード（賞味期限・ステータス・登録日含む）を UUID 付き v2 スキーマへ移行します。
- **日次自動スケジュール**：
  - `03:00 JST`：未処理・失敗アイテムの賞味期限バックフィル（最大 5 件/日）
  - `03:30 JST`：SQLite オンラインバックアップ（日次 7 世代 ＋ 週次 4 世代を自動ローテーション）
- **プライバシー保護**：
  - クラウド VLM へ送信する画像は、サーバー側で EXIF / GPS / XMP メタデータを物理除去した 1280px WebP のみです。
  - 貴重品・処方薬・個人書類などは、撮影画面の **「🔒 ローカルのみ（非送信）」** または **送信前黒塗りマスク** を利用することでクラウドへ一切送信せずに管理できます。

---

## 開発・テストコマンド

```bash
# バックエンド単体・移行・検索・契約テスト（73件）
uv run pytest tests/unit/ -v

# Python Lint
uv run ruff check src/ tests/unit/ scripts/verify_vlm.py

# フロントエンド型検査 ＆ 本番ビルド
cd web && npm run typecheck && npm run build

# ローカル SLM 食品判定ベンチマーク
docker compose run --rm benchmark
```
