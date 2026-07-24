from io import BytesIO

import pytest
from PIL import Image, features

from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_bytes,
)
from fast_domain.exceptions import ValidationError


def _png_bytes(width: int, height: int) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color="red").save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.skipif(not features.check("avif"), reason="Pillow lacks libavif support")
def test_validate_image_bytes_accepts_avif():
    buf = BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="AVIF")

    image_format, size = validate_image_bytes(buf.getvalue())

    assert image_format == "AVIF"
    assert size == (4, 4)


def test_validate_image_bytes_returns_format_and_size():
    image_format, size = validate_image_bytes(_png_bytes(2, 3))

    assert image_format == "PNG"
    assert size == (2, 3)


def test_validate_image_bytes_rejects_disallowed_format():
    with pytest.raises(ValidationError, match="Image format"):
        validate_image_bytes(_png_bytes(1, 1), allowed_formats=["JPEG"])


def test_validate_image_bytes_rejects_pixel_count_over_limit(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "image_max_pixels", 1)

    with pytest.raises(ValidationError, match="max pixel"):
        validate_image_bytes(_png_bytes(2, 1))


@pytest.mark.parametrize(
    ("image_format", "expected"),
    [
        ("JPEG", (".jpg", "image/jpeg")),
        ("PNG", (".png", "image/png")),
        ("GIF", (".gif", "image/gif")),
        ("WEBP", (".webp", "image/webp")),
        ("AVIF", (".avif", "image/avif")),
    ],
)
def test_canonical_image_file_metadata_returns_extension_and_mime_type(
    image_format,
    expected,
):
    assert canonical_image_file_metadata(image_format) == expected


def test_canonical_image_file_metadata_rejects_unsupported_format():
    with pytest.raises(ValidationError, match="unsupported image format"):
        canonical_image_file_metadata("BMP")
