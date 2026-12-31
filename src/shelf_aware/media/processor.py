"""Privacy-first image & PDF processor for ShelfAware v2.0.

Guarantees:
1. Enforces UPLOAD_MAX_BYTES (default 20MB).
2. Decodes JPEG, PNG, WebP, iPhone HEIC/HEIF (direct Shortcuts POST or file share), and PDF.
3. Applies EXIF orientation, then constructs a fresh pixel-only Image stripping 100% of EXIF/GPS/XMP/IPTC.
4. Generates aspect-ratio-preserving WebP derivatives (1920px display, 1280px VLM, 400px thumb)
   so canonical [0.0, 1.0] normalized bounding boxes map identically across every derivative.
5. Provides deterministic Japanese OCR date normalization (Reiwa, 2-digit years, month-only, year-less).
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pillow_heif
from PIL import Image, ImageOps

from shelf_aware.config import settings
from shelf_aware.constants import CROPS_DIR, FLOORPLANS_DIR, JST, SNAPSHOTS_DIR

pillow_heif.register_heif_opener()

DISPLAY_MAX_EDGE = 1920
VLM_MAX_EDGE = 1280
THUMB_MAX_EDGE = 400
CROP_MAX_EDGE = 160


class MediaValidationError(ValueError):
    """Raised when uploaded media exceeds limits or is unsupported/corrupt."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ProcessedMedia:
    sha256: str
    display_path: Path
    vlm_path: Path
    thumb_path: Path
    width_px: int
    height_px: int
    vlm_width_px: int
    vlm_height_px: int


@dataclass(frozen=True)
class NormalizedDateResult:
    iso_date: str | None
    needs_confirmation: bool = False


def strip_metadata_and_orient(img: Image.Image) -> Image.Image:
    """Apply EXIF orientation and return a fresh RGB image with ZERO EXIF/GPS/XMP metadata."""
    oriented = ImageOps.exif_transpose(img)
    rgb = oriented.convert("RGB")
    # Reconstruct pixel-only image so no EXIF, GPS, ICC, or XMP bytes survive.
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    return clean


def _resize_preserve_aspect(img: Image.Image, max_edge: int) -> Image.Image:
    w, h = img.size
    longest = max(w, h)
    if longest <= max_edge:
        return img.copy()
    scale = max_edge / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def _decode_pdf_first_page(raw_bytes: bytes, page_index: int = 0) -> Image.Image:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(raw_bytes)
    try:
        n_pages = len(pdf)
        if n_pages == 0:
            raise MediaValidationError("PDF has no pages.")
        if page_index < 0 or page_index >= min(n_pages, settings.PDF_MAX_PAGES):
            raise MediaValidationError(f"PDF page_index must be in 0..{min(n_pages, settings.PDF_MAX_PAGES) - 1}.")
        page = pdf[page_index]
        scale = settings.PDF_RENDER_DPI / 72.0
        bitmap = page.render(scale=scale)
        pil_img = bitmap.to_pil()
        return strip_metadata_and_orient(pil_img)
    finally:
        pdf.close()


def decode_clean_image(raw_bytes: bytes, filename: str = "", page_index: int = 0) -> Image.Image:
    """Decode JPEG/PNG/WebP/HEIC/PDF bytes into a clean, EXIF-free RGB PIL Image."""
    if not raw_bytes:
        raise MediaValidationError("Empty file uploaded.")
    if len(raw_bytes) > settings.UPLOAD_MAX_BYTES:
        raise MediaValidationError(
            f"File exceeds maximum allowed size ({settings.UPLOAD_MAX_BYTES // (1024 * 1024)} MB).",
            status_code=413,
        )

    is_pdf = raw_bytes[:5] == b"%PDF-" or filename.lower().endswith(".pdf")
    if is_pdf:
        return _decode_pdf_first_page(raw_bytes, page_index=page_index)

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            return strip_metadata_and_orient(img)
    except Exception as e:
        raise MediaValidationError(f"Unsupported or corrupted image file: {e}") from e


def process_and_save_media(
    raw_bytes: bytes,
    media_id: str,
    kind: str = "snapshot",
    filename: str = "",
    page_index: int = 0,
    target_dir: Path | None = None,
) -> ProcessedMedia:
    """Decode, strip all EXIF/GPS metadata, and write WebP derivatives."""
    base_dir = target_dir or (FLOORPLANS_DIR if kind == "floorplan" else SNAPSHOTS_DIR)
    base_dir.mkdir(parents=True, exist_ok=True)

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    clean_img = decode_clean_image(raw_bytes, filename=filename, page_index=page_index)

    display_img = _resize_preserve_aspect(clean_img, DISPLAY_MAX_EDGE)
    vlm_img = _resize_preserve_aspect(clean_img, VLM_MAX_EDGE)
    thumb_img = _resize_preserve_aspect(clean_img, THUMB_MAX_EDGE)

    display_path = base_dir / f"{media_id}.webp"
    vlm_path = base_dir / f"{media_id}_vlm.webp"
    thumb_path = base_dir / f"{media_id}_thumb.webp"

    display_img.save(display_path, format="WEBP", quality=84, method=4)
    vlm_img.save(vlm_path, format="WEBP", quality=80, method=4)
    thumb_img.save(thumb_path, format="WEBP", quality=75, method=4)

    return ProcessedMedia(
        sha256=sha256,
        display_path=display_path,
        vlm_path=vlm_path,
        thumb_path=thumb_path,
        width_px=display_img.size[0],
        height_px=display_img.size[1],
        vlm_width_px=vlm_img.size[0],
        vlm_height_px=vlm_img.size[1],
    )


def normalize_bbox(
    raw_bbox: Any,
    ref_width: int = VLM_MAX_EDGE,
    ref_height: int = VLM_MAX_EDGE,
) -> dict[str, float] | None:
    """Normalize a VLM bounding box into canonical [0.0, 1.0] {xmin, ymin, xmax, ymax}.

    Supports:
    - Named dict: {"xmin": ..., "ymin": ..., "xmax": ..., "ymax": ...}
    - 0.0..1.0 normalized floats
    - 0..1000 VLM standard integer coordinates
    - Pixel coordinates relative to ref_width x ref_height
    """
    if isinstance(raw_bbox, dict):
        keys = {k.lower().strip(): v for k, v in raw_bbox.items()}
        try:
            xmin = float(keys["xmin"])
            ymin = float(keys["ymin"])
            xmax = float(keys["xmax"])
            ymax = float(keys["ymax"])
        except (KeyError, TypeError, ValueError):
            return None
    elif isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
        try:
            xmin, ymin, xmax, ymax = [float(v) for v in raw_bbox]
        except (TypeError, ValueError):
            return None
    else:
        return None

    max_val = max(xmin, ymin, xmax, ymax)
    if max_val <= 1.001:
        # Already normalized 0..1
        pass
    elif max_val <= 1000.0 and (max_val <= 1000.0 and max(ref_width, ref_height) != 1000):
        # Standard 0..1000 VLM scale
        xmin /= 1000.0
        ymin /= 1000.0
        xmax /= 1000.0
        ymax /= 1000.0
    else:
        # Pixel coordinates relative to VLM image dimensions
        w = max(1, ref_width)
        h = max(1, ref_height)
        xmin /= w
        xmax /= w
        ymin /= h
        ymax /= h

    # Ensure ordering and clamp to [0, 1]
    x1, x2 = sorted((max(0.0, min(1.0, xmin)), max(0.0, min(1.0, xmax))))
    y1, y2 = sorted((max(0.0, min(1.0, ymin)), max(0.0, min(1.0, ymax))))
    if (x2 - x1) < 0.005 or (y2 - y1) < 0.005:
        return None

    return {
        "xmin": round(x1, 4),
        "ymin": round(y1, 4),
        "xmax": round(x2, 4),
        "ymax": round(y2, 4),
    }


def generate_item_crop(
    source_image_path: Path,
    bbox_norm: dict[str, float],
    crop_id: str,
    crops_dir: Path | None = None,
    padding_ratio: float = 0.08,
) -> Path | None:
    """Generate a ~15KB 160px WebP thumbnail crop from canonical [0.0, 1.0] bbox."""
    if not source_image_path.exists():
        return None
    out_dir = crops_dir or CROPS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(source_image_path) as img:
        w, h = img.size
        bw = bbox_norm["xmax"] - bbox_norm["xmin"]
        bh = bbox_norm["ymax"] - bbox_norm["ymin"]
        pad_x = bw * padding_ratio
        pad_y = bh * padding_ratio

        left = int(round(max(0.0, bbox_norm["xmin"] - pad_x) * w))
        top = int(round(max(0.0, bbox_norm["ymin"] - pad_y) * h))
        right = int(round(min(1.0, bbox_norm["xmax"] + pad_x) * w))
        bottom = int(round(min(1.0, bbox_norm["ymax"] + pad_y) * h))

        if right <= left + 2 or bottom <= top + 2:
            return None

        cropped = img.crop((left, top, right, bottom))
        resized = _resize_preserve_aspect(cropped, CROP_MAX_EDGE)
        out_path = out_dir / f"{crop_id}.webp"
        resized.save(out_path, format="WEBP", quality=75, method=4)
        return out_path


# ---------------------------------------------------------------------------
# Japanese OCR Expiry Date Normalization (F-04)
# ---------------------------------------------------------------------------

_REIWA_RE = re.compile(r"(?:令和|R)\s*(\d{1,2})\s*[./\-年]\s*(\d{1,2})(?:\s*[./\-月]\s*(\d{1,2})\s*日?)?", re.IGNORECASE)
_YMD_RE = re.compile(r"(\d{2,4})\s*[./\-年]\s*(\d{1,2})\s*[./\-月]\s*(\d{1,2})\s*日?")
_YM_RE = re.compile(r"(\d{2,4})\s*[./\-年]\s*(\d{1,2})\s*月?(?!\d)")
_MD_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[./\-月]\s*(\d{1,2})\s*日?(?!\d)")


def _expand_year(year: int, ref_year: int) -> int | None:
    if year >= 100:
        if ref_year - 2 <= year <= ref_year + 20:
            return year
        return None
    # 2-digit year rule: 00..99 -> 2000 + yy bounded to [ref_year - 1, ref_year + 15]
    candidate = 2000 + year
    if ref_year - 1 <= candidate <= ref_year + 15:
        return candidate
    return None


def _safe_date(year: int, month: int, day: int) -> dt.date | None:
    if not (1 <= month <= 12):
        return None
    max_day = calendar.monthrange(year, month)[1]
    if not (1 <= day <= max_day):
        return None
    return dt.date(year, month, day)


def normalize_ocr_date(raw_text: str | None, captured_date: dt.date | None = None) -> NormalizedDateResult:
    """Deterministically normalize Japanese package OCR date strings to YYYY-MM-DD.

    Handles:
    - Full YYYY.MM.DD / YYYY/MM/DD / YYYY-MM-DD / YYYY年M月D日
    - 2-digit year YY.MM.DD (bounded to [ref_year - 1, ref_year + 15])
    - Reiwa era R9.3.15 / 令和9年3月15日 (2018 + N)
    - Month-only YYYY.MM / YY.MM (defaults to end of month, needs_confirmation=False)
    - Year-less M/D or M.D (nearest date in [-30d, +335d] from captured_date, needs_confirmation=True)
    """
    if not raw_text or not raw_text.strip():
        return NormalizedDateResult(None)

    ref = captured_date or dt.datetime.now(JST).date()
    text = unicodedata.normalize("NFKC", raw_text).strip()

    # 1. Reiwa era
    m = _REIWA_RE.search(text)
    if m:
        year = 2018 + int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3)) if m.group(3) else calendar.monthrange(year, month)[1]
        d = _safe_date(year, month, day)
        return NormalizedDateResult(d.isoformat() if d else None, needs_confirmation=False)

    # 2. Y-M-D (4-digit or 2-digit year)
    m = _YMD_RE.search(text)
    if m:
        y_raw, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        year = _expand_year(y_raw, ref.year)
        if year is not None:
            d = _safe_date(year, month, day)
            if d:
                return NormalizedDateResult(d.isoformat(), needs_confirmation=False)

    # 3. Y-M (month only -> end of month)
    m = _YM_RE.search(text)
    if m:
        y_raw, month = int(m.group(1)), int(m.group(2))
        year = _expand_year(y_raw, ref.year)
        if year is not None and 1 <= month <= 12:
            day = calendar.monthrange(year, month)[1]
            d = _safe_date(year, month, day)
            if d:
                return NormalizedDateResult(d.isoformat(), needs_confirmation=False)

    # 4. Year-less M/D -> nearest date in [ref - 30d, ref + 335d]
    m = _MD_RE.search(text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        for cand_year in (ref.year, ref.year + 1, ref.year - 1):
            d = _safe_date(cand_year, month, day)
            if d is None:
                continue
            delta = (d - ref).days
            if -30 <= delta <= 335:
                return NormalizedDateResult(d.isoformat(), needs_confirmation=True)

    return NormalizedDateResult(None)
