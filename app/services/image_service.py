"""Image validation, pixel-count limits, EXIF stripping, compression, and ID blurring."""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from app.config import MAX_IMAGE_PIXELS, MAX_UPLOAD_BYTES, PUBLIC_IMAGE_MAX_DIM

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails security, type, size, or pixel limits."""


@dataclass(frozen=True)
class ProcessedImage:
    """Sanitized image outputs ready for private/public storage."""

    clean_bytes: bytes
    blurred_bytes: bytes
    mime_type: str


def detect_image_mime(raw_bytes: bytes) -> str | None:
    """Detect JPEG, PNG, or WebP from magic bytes; returns MIME string or None."""
    if len(raw_bytes) < 12:
        return None
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    return None


def _to_rgb(image: Image.Image) -> Image.Image:
    """Normalize any Pillow image mode to RGB over a white backdrop for safe JPEG encoding."""
    transposed = ImageOps.exif_transpose(image)
    if transposed.mode in ("RGBA", "LA") or (
        transposed.mode == "P" and "transparency" in transposed.info
    ):
        rgba = transposed.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return transposed.convert("RGB")


def _encode_clean_jpeg(image: Image.Image, max_dim: int, quality: int = 85) -> bytes:
    """Resize and re-encode image without EXIF or metadata chunks."""
    resized = image.copy()
    resized.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    output = BytesIO()
    resized.save(output, format="JPEG", quality=quality, optimize=True)
    return output.getvalue()


def _open_and_verify_rgb(raw_bytes: bytes) -> Image.Image:
    """Verify pixel-count limits and decode image into RGB; raises ImageValidationError."""
    try:
        with Image.open(BytesIO(raw_bytes)) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0 or (width * height) > MAX_IMAGE_PIXELS:
                raise ImageValidationError(
                    f"Image pixel count exceeds the {MAX_IMAGE_PIXELS:,} pixel limit."
                )
            opened.verify()
        with Image.open(BytesIO(raw_bytes)) as opened:
            return _to_rgb(opened)
    except Image.DecompressionBombError as exc:
        raise ImageValidationError(
            f"Image pixel count exceeds the {MAX_IMAGE_PIXELS:,} pixel limit."
        ) from exc
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Image file is corrupted or unreadable.") from exc


def process_uploaded_image(raw_bytes: bytes) -> ProcessedImage:
    """Validate upload, strip EXIF/GPS, and build blur variant; raises ImageValidationError."""
    if not raw_bytes:
        raise ImageValidationError("Uploaded image file is empty.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ImageValidationError("Image exceeds the 5 MB upload limit.")
    if detect_image_mime(raw_bytes) is None:
        raise ImageValidationError(
            "Unsupported file content. Only valid JPEG, PNG, or WebP images are accepted."
        )

    rgb_image = _open_and_verify_rgb(raw_bytes)
    clean_bytes = _encode_clean_jpeg(rgb_image, max_dim=PUBLIC_IMAGE_MAX_DIM, quality=85)
    blurred = rgb_image.copy()
    blurred.thumbnail((PUBLIC_IMAGE_MAX_DIM, PUBLIC_IMAGE_MAX_DIM), Image.Resampling.LANCZOS)
    blurred_bytes = _encode_clean_jpeg(
        blurred.filter(ImageFilter.GaussianBlur(radius=18)),
        max_dim=PUBLIC_IMAGE_MAX_DIM,
        quality=80,
    )
    return ProcessedImage(
        clean_bytes=clean_bytes, blurred_bytes=blurred_bytes, mime_type="image/jpeg"
    )
