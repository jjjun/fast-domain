"""Validation shared by audio asset upload and byte-based creation."""

import mimetypes

from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import FileSizeExceededError, InvalidMimeTypeError
from fast_domain.files import file_upload_service

AUDIO_ALLOWED_MIME_TYPES = {"audio/mpeg", "audio/wav", "audio/ogg"}


def validate_audio_asset_upload(
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes | None,
) -> None:
    """Validate audio extension, MIME metadata, content signature, and size."""
    file_upload_service.validate_file_metadata(
        filename=filename,
        content_type=content_type,
        allowed_extensions=fast_domain_config.assets.audio_allowed_extensions,
    )
    resolved_content_type = content_type or mimetypes.guess_type(filename or "")[0]
    if resolved_content_type and resolved_content_type not in AUDIO_ALLOWED_MIME_TYPES:
        raise InvalidMimeTypeError(resolved_content_type)
    if data is None:
        return

    if len(data) > file_upload_service.settings.max_file_size:
        raise FileSizeExceededError(
            len(data), file_upload_service.settings.max_file_size
        )
    file_upload_service.validate_file_content(
        filename=filename or "",
        content_type=content_type,
        data=data,
    )
    detected_mime = file_upload_service.detect_mime_from_header(data)
    if detected_mime not in AUDIO_ALLOWED_MIME_TYPES:
        raise InvalidMimeTypeError(detected_mime or "application/octet-stream")
