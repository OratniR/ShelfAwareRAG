"""Unit tests for EXIF/GPS stripping, HEIC decoding, canonical bbox normalization, and Japanese OCR dates."""

import datetime as dt
import io

import pillow_heif
from PIL import Image

from shelf_aware.media.processor import (
    MediaValidationError,
    generate_item_crop,
    normalize_bbox,
    normalize_ocr_date,
    process_and_save_media,
)


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (640, 480), color=(200, 120, 60))
    exif = Image.Exif()
    # 0x8825 = GPSInfo IFD pointer, 0x010F = Make, 0x0110 = Model
    exif[0x010F] = "Apple"
    exif[0x0110] = "iPhone 16 Pro"
    exif[0x013B] = "SECRET_HOME_GPS_MARKER"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    raw = buf.getvalue()
    assert b"SECRET_HOME_GPS_MARKER" in raw
    return raw


def _heic_sample_bytes() -> bytes:
    img = Image.new("RGB", (400, 300), color=(40, 180, 90))
    heif_file = pillow_heif.from_pillow(img)
    buf = io.BytesIO()
    heif_file.save(buf, quality=80)
    return buf.getvalue()


def test_exif_and_gps_metadata_completely_stripped(tmp_path):
    raw = _jpeg_with_gps()
    media = process_and_save_media(raw, media_id="test_gps", kind="snapshot", target_dir=tmp_path)

    for p in (media.display_path, media.vlm_path, media.thumb_path):
        data = p.read_bytes()
        assert b"SECRET_HOME_GPS_MARKER" not in data
        assert b"iPhone 16 Pro" not in data
        with Image.open(p) as opened:
            assert len(opened.getexif()) == 0


def test_direct_heic_binary_decoded_and_converted_to_webp(tmp_path):
    heic_bytes = _heic_sample_bytes()
    media = process_and_save_media(heic_bytes, media_id="test_heic", filename="IMG_0001.HEIC", target_dir=tmp_path)
    assert media.display_path.exists()
    assert media.width_px == 400
    assert media.height_px == 300


def test_upload_size_limit_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr("shelf_aware.media.processor.settings.UPLOAD_MAX_BYTES", 100)
    try:
        process_and_save_media(b"x" * 200, media_id="too_big", target_dir=tmp_path)
        assert False, "Expected MediaValidationError"
    except MediaValidationError as e:
        assert e.status_code == 413


def test_normalize_bbox_0_1000_and_pixel_and_crop(tmp_path):
    b1 = normalize_bbox({"xmin": 100, "ymin": 200, "xmax": 500, "ymax": 800})
    assert b1 == {"xmin": 0.1, "ymin": 0.2, "xmax": 0.5, "ymax": 0.8}

    b2 = normalize_bbox({"xmin": 0.25, "ymin": 0.25, "xmax": 0.75, "ymax": 0.75})
    assert b2 == {"xmin": 0.25, "ymin": 0.25, "xmax": 0.75, "ymax": 0.75}

    b3 = normalize_bbox({"xmin": 640, "ymin": 360, "xmax": 1280, "ymax": 720}, ref_width=1280, ref_height=720)
    assert b3 == {"xmin": 0.5, "ymin": 0.5, "xmax": 1.0, "ymax": 1.0}

    # Crop generation
    raw = _jpeg_with_gps()
    media = process_and_save_media(raw, media_id="crop_src", target_dir=tmp_path)
    crop_path = generate_item_crop(media.display_path, b1, crop_id="item_1", crops_dir=tmp_path / "crops")
    assert crop_path is not None and crop_path.exists()


def test_normalize_ocr_date_japanese_formats():
    ref = dt.date(2026, 12, 30)

    # Full 4-digit year
    assert normalize_ocr_date("2027.03.15", ref).iso_date == "2027-03-15"
    assert normalize_ocr_date("2027年3月5日", ref).iso_date == "2027-03-05"

    # 2-digit year (must NOT become 1927!)
    assert normalize_ocr_date("27/04/10", ref).iso_date == "2027-04-10"
    assert normalize_ocr_date("27.02.28", ref).iso_date == "2027-02-28"

    # Reiwa era (R9 = 2027)
    assert normalize_ocr_date("R9.5.20", ref).iso_date == "2027-05-20"
    assert normalize_ocr_date("令和9年6月", ref).iso_date == "2027-06-30"

    # Month only -> end of month
    assert normalize_ocr_date("2027.02", ref).iso_date == "2027-02-28"

    # Year-less -> nearest future date + needs_confirmation=True
    res = normalize_ocr_date("1/15", ref)
    assert res.iso_date == "2027-01-15"
    assert res.needs_confirmation is True
