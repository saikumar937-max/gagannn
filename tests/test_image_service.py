"""Tests for image validation, EXIF stripping, resizing, and ID-card blurring."""

from io import BytesIO

import pytest
from PIL import Image

from app.config import MAX_UPLOAD_BYTES
from app.services.image_service import ImageValidationError, process_uploaded_image


def _make_image_bytes(
    fmt: str = "JPEG",
    size: tuple[int, int] = (200, 150),
    with_exif: bool = False,
) -> bytes:
    img = Image.new("RGB", size, color=(40, 110, 180))
    buf = BytesIO()
    save_kwargs: dict[str, object] = {}
    if with_exif and fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010F] = "TestCamera"
        exif[0x0110] = "GPS-Enabled-Phone"
        save_kwargs["exif"] = exif.tobytes()
    img.save(buf, format=fmt, **save_kwargs)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_process_valid_formats(fmt: str) -> None:
    """JPEG, PNG, and WebP images are accepted, re-encoded, and blurred."""
    raw = _make_image_bytes(fmt=fmt)
    processed = process_uploaded_image(raw)
    assert processed.mime_type == "image/jpeg"
    assert processed.clean_bytes.startswith(b"\xff\xd8\xff")
    assert processed.blurred_bytes.startswith(b"\xff\xd8\xff")
    assert processed.clean_bytes != processed.blurred_bytes


def test_exif_metadata_is_stripped_and_image_resized() -> None:
    """Uploaded EXIF/GPS metadata is stripped and large images are scaled down."""
    raw = _make_image_bytes(fmt="JPEG", size=(1600, 1200), with_exif=True)
    processed = process_uploaded_image(raw)
    with Image.open(BytesIO(processed.clean_bytes)) as result:
        assert max(result.size) <= 1024
        assert len(result.getexif()) == 0


def test_rejects_fake_extension_magic_bytes() -> None:
    """Non-image bytes disguised with an image filename are rejected."""
    with pytest.raises(ImageValidationError, match="Unsupported file content"):
        process_uploaded_image(b"not-an-image-just-plain-text-payload")


def test_rejects_oversized_upload() -> None:
    """Files larger than 5 MB are rejected."""
    oversized = b"\xff\xd8\xff" + (b"\x00" * (MAX_UPLOAD_BYTES + 1))
    with pytest.raises(ImageValidationError, match="5 MB"):
        process_uploaded_image(oversized)


def test_rejects_corrupted_jpeg_header() -> None:
    """Corrupted bytes starting with JPEG magic bytes fail Pillow verification."""
    with pytest.raises(ImageValidationError, match="corrupted"):
        process_uploaded_image(b"\xff\xd8\xff\xe0" + b"corrupt-body-bytes-12345")


def test_rejects_excessive_pixel_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """Images exceeding the configured pixel-count limit are rejected safely."""
    import app.services.image_service as image_service

    monkeypatch.setattr(image_service, "MAX_IMAGE_PIXELS", 5_000)
    raw = _make_image_bytes(fmt="JPEG", size=(100, 100))
    with pytest.raises(ImageValidationError, match="pixel count"):
        image_service.process_uploaded_image(raw)
