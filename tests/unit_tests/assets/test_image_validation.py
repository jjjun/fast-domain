from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, UnidentifiedImageError, features

from fast_domain.assets.services import image_validation
from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_bytes,
    validate_image_path,
)
from fast_domain.exceptions import ValidationError
from tests.fixtures.images import image_bytes, png_bytes


def _validate_as_bytes(content: bytes, tmp_path: Path, **kwargs):
    return validate_image_bytes(content, **kwargs)


def _validate_as_path(content: bytes, tmp_path: Path, **kwargs):
    path = tmp_path / "image.bin"
    path.write_bytes(content)
    return validate_image_path(path, **kwargs)


both_validators = pytest.mark.parametrize(
    "validate",
    [_validate_as_bytes, _validate_as_path],
    ids=["bytes", "path"],
)


class _StandInImage:
    """Image stand-in whose size and format are free of what Pillow can decode."""

    def __init__(self, *, image_format="PNG", size=(2, 3), verify_error=None):
        self.format = image_format
        self.size = size
        self.verify_calls = 0
        self._verify_error = verify_error

    def __enter__(self):
        return self

    def __exit__(self, *_exc_info):
        return False

    def verify(self):
        self.verify_calls += 1
        if self._verify_error is not None:
            raise self._verify_error


@pytest.mark.skipif(not features.check("avif"), reason="Pillow lacks libavif support")
def test_validate_image_bytes_accepts_avif():
    buf = BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="AVIF")

    image_format, size = validate_image_bytes(buf.getvalue())

    assert image_format == "AVIF"
    assert size == (4, 4)


def test_validate_image_bytes_returns_format_and_size():
    image_format, size = validate_image_bytes(png_bytes(size=(2, 3)))

    assert image_format == "PNG"
    assert size == (2, 3)


def test_validate_image_bytes_rejects_disallowed_format():
    with pytest.raises(ValidationError, match="Image format"):
        validate_image_bytes(png_bytes(size=(1, 1)), allowed_formats=["JPEG"])


def test_validate_image_bytes_rejects_pixel_count_over_limit(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "image_max_pixels", 1)

    with pytest.raises(ValidationError, match="max pixel"):
        validate_image_bytes(png_bytes(size=(2, 1)))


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


@both_validators
def test_image_validators_return_format_and_size(validate, tmp_path):
    result = validate(image_bytes("JPEG", size=(4, 5)), tmp_path)

    assert result == ("JPEG", (4, 5))


@both_validators
def test_image_validators_accept_a_listed_format(validate, tmp_path):
    result = validate(png_bytes(size=(2, 3)), tmp_path, allowed_formats=["JPEG", "PNG"])

    assert result == ("PNG", (2, 3))


@both_validators
def test_image_validators_reject_an_unlisted_format(validate, tmp_path):
    with pytest.raises(ValidationError) as excinfo:
        validate(png_bytes(size=(2, 3)), tmp_path, allowed_formats=["JPEG", "WEBP"])

    assert str(excinfo.value) == "Image format must be one of: JPEG, WEBP"


@both_validators
def test_image_validators_reject_every_format_for_an_empty_list(validate, tmp_path):
    content = png_bytes(size=(2, 3))

    with pytest.raises(ValidationError, match="Image format must be one of"):
        validate(content, tmp_path, allowed_formats=[])

    assert validate(content, tmp_path, allowed_formats=None) == ("PNG", (2, 3))


@both_validators
def test_image_validators_apply_the_pixel_limit(validate, tmp_path, monkeypatch):
    from fast_domain.config import config

    content = png_bytes(size=(20, 10))

    monkeypatch.setattr(config.assets, "image_max_pixels", 200)
    assert validate(content, tmp_path) == ("PNG", (20, 10))

    monkeypatch.setattr(config.assets, "image_max_pixels", 199)
    with pytest.raises(ValidationError) as excinfo:
        validate(content, tmp_path)
    assert str(excinfo.value) == "image exceeds max pixel count of 199"


@both_validators
def test_image_validators_check_the_pixel_limit_before_the_format(
    validate, tmp_path, monkeypatch
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "image_max_pixels", 199)

    with pytest.raises(ValidationError, match="max pixel"):
        validate(png_bytes(size=(20, 10)), tmp_path, allowed_formats=["JPEG"])


@both_validators
def test_image_validators_check_the_dimensions_first(validate, tmp_path, monkeypatch):
    from fast_domain.config import config

    # Negative sides multiply to a pixel count over the limit, so each of the
    # three checks would reject this image; the dimension check must answer.
    image = _StandInImage(image_format="GIF", size=(-2, -3))
    monkeypatch.setattr(config.assets, "image_max_pixels", 1)
    monkeypatch.setattr(image_validation.Image, "open", lambda source: image)

    with pytest.raises(ValidationError) as excinfo:
        validate(b"unused", tmp_path, allowed_formats=["PNG"])

    assert str(excinfo.value) == "image dimensions must be positive"
    assert image.verify_calls == 0


@both_validators
def test_image_validators_check_the_format_before_verifying_the_data(
    validate, tmp_path, monkeypatch
):
    image = _StandInImage(image_format="GIF", verify_error=OSError("broken data"))
    monkeypatch.setattr(image_validation.Image, "open", lambda source: image)

    with pytest.raises(ValidationError, match="Image format"):
        validate(b"unused", tmp_path, allowed_formats=["PNG"])

    assert image.verify_calls == 0


@both_validators
def test_image_validators_report_a_failed_verification_as_an_invalid_image(
    validate, tmp_path, monkeypatch
):
    verify_error = OSError("broken data")
    image = _StandInImage(verify_error=verify_error)
    monkeypatch.setattr(image_validation.Image, "open", lambda source: image)

    with pytest.raises(ValidationError) as excinfo:
        validate(b"unused", tmp_path)

    assert str(excinfo.value) == "Invalid image file"
    assert excinfo.value.__cause__ is verify_error
    assert image.verify_calls == 1


@both_validators
def test_image_validators_report_unreadable_data_as_an_invalid_image(validate, tmp_path):
    with pytest.raises(ValidationError) as excinfo:
        validate(b"this is not an image", tmp_path)

    assert str(excinfo.value) == "Invalid image file"
    assert isinstance(excinfo.value.__cause__, UnidentifiedImageError)


@both_validators
def test_image_validators_report_truncated_data_as_an_invalid_image(validate, tmp_path):
    content = png_bytes(size=(2, 3))

    with pytest.raises(ValidationError) as excinfo:
        validate(content[:-20], tmp_path)

    assert str(excinfo.value) == "Invalid image file"
    assert isinstance(excinfo.value.__cause__, OSError)


def test_validate_image_bytes_rejects_empty_content_without_opening_it(monkeypatch):
    def fail_open(source):
        raise AssertionError("empty content must not be opened")

    monkeypatch.setattr(image_validation.Image, "open", fail_open)

    with pytest.raises(ValidationError) as excinfo:
        validate_image_bytes(b"")

    assert str(excinfo.value) == "image content is empty"


def test_validate_image_bytes_reports_content_that_is_not_bytes_as_an_invalid_image():
    # How it works today, not a requirement: content of another type is
    # reported like corrupt image data.
    with pytest.raises(ValidationError) as excinfo:
        validate_image_bytes("not bytes")

    assert str(excinfo.value) == "Invalid image file"
    assert isinstance(excinfo.value.__cause__, TypeError)


def test_validate_image_bytes_opens_an_in_memory_copy_of_the_content(monkeypatch):
    sources = []
    real_open = Image.open

    def recording_open(source):
        sources.append(source)
        return real_open(source)

    content = png_bytes(size=(2, 3))
    monkeypatch.setattr(image_validation.Image, "open", recording_open)

    validate_image_bytes(content)

    assert len(sources) == 1
    assert isinstance(sources[0], BytesIO)
    assert sources[0].getvalue() == content


def test_validate_image_path_reports_an_empty_file_as_an_invalid_image(tmp_path):
    path = tmp_path / "empty.png"
    path.write_bytes(b"")

    with pytest.raises(ValidationError) as excinfo:
        validate_image_path(path)

    assert str(excinfo.value) == "Invalid image file"


def test_validate_image_path_reports_a_missing_file_as_an_invalid_image(tmp_path):
    with pytest.raises(ValidationError) as excinfo:
        validate_image_path(tmp_path / "missing.png")

    assert str(excinfo.value) == "Invalid image file"
    assert isinstance(excinfo.value.__cause__, FileNotFoundError)


@pytest.mark.parametrize(
    ("content", "allowed_formats", "accepted"),
    [
        pytest.param(png_bytes(size=(2, 3)), None, True, id="accepted"),
        pytest.param(png_bytes(size=(2, 3)), ["JPEG"], False, id="rejected-format"),
        pytest.param(png_bytes(size=(2, 3))[:-20], None, False, id="truncated"),
    ],
)
def test_validate_image_path_lets_pillow_open_the_path_and_closes_the_file(
    tmp_path, monkeypatch, content, allowed_formats, accepted
):
    opened = []
    real_open = Image.open

    def recording_open(source):
        image = real_open(source)
        opened.append((source, image.fp))
        return image

    path = tmp_path / "image.png"
    path.write_bytes(content)
    monkeypatch.setattr(image_validation.Image, "open", recording_open)

    if accepted:
        validate_image_path(path, allowed_formats=allowed_formats)
    else:
        with pytest.raises(ValidationError):
            validate_image_path(path, allowed_formats=allowed_formats)

    assert len(opened) == 1
    source, file_handle = opened[0]
    assert source is path
    assert file_handle.closed
