"""Shared image validation helpers for uploads and downloaded assets."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from pathlib import Path

from PIL import Image

from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import ValidationError

_CANONICAL_IMAGE_FILE_METADATA_BY_FORMAT = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "GIF": (".gif", "image/gif"),
    "WEBP": (".webp", "image/webp"),
    "AVIF": (".avif", "image/avif"),
}


def canonical_image_file_metadata(image_format: str) -> tuple[str, str]:
    """Return canonical (extension, MIME type) metadata for a detected image format."""
    normalized_format = (image_format or "").upper()
    metadata = _CANONICAL_IMAGE_FILE_METADATA_BY_FORMAT.get(normalized_format)
    if metadata is None:
        raise ValidationError(f"unsupported image format: {normalized_format or 'unknown'}")
    return metadata


def validate_image_bytes(
    content: bytes,
    *,
    allowed_formats: list[str] | None = None,
) -> tuple[str, tuple[int, int]]:
    """Validate image bytes and return (format, (width, height))."""
    if not content:
        raise ValidationError("image content is empty")

    return _validate_image(
        lambda: Image.open(BytesIO(content)),
        allowed_formats=allowed_formats,
    )


def validate_image_path(
    path: Path,
    *,
    allowed_formats: list[str] | None = None,
) -> tuple[str, tuple[int, int]]:
    """Validate an image file without loading its complete body into memory."""
    return _validate_image(lambda: Image.open(path), allowed_formats=allowed_formats)


def _validate_image(
    open_image: Callable[[], Image.Image],
    *,
    allowed_formats: list[str] | None,
) -> tuple[str, tuple[int, int]]:
    """Validate the image ``open_image`` opens and return (format, (width, height)).

    ``open_image`` is called inside the error handling, so a source that cannot
    be opened is reported as an invalid image file, like corrupt image data.
    """
    max_pixels = fast_domain_config.assets.image_max_pixels

    try:
        with open_image() as image:
            image_format = (image.format or "").upper()
            width, height = image.size
            if width <= 0 or height <= 0:
                raise ValidationError("image dimensions must be positive")
            if width * height > max_pixels:
                raise ValidationError(f"image exceeds max pixel count of {max_pixels}")
            if allowed_formats is not None and image_format not in allowed_formats:
                raise ValidationError(
                    f"Image format must be one of: {', '.join(allowed_formats)}"
                )
            image.verify()
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Invalid image file") from exc

    return image_format, (width, height)
