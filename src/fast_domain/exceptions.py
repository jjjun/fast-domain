"""Shared exceptions used by fast-domain features."""

from __future__ import annotations

from repom.exceptions import is_unique_violation as is_unique_violation


class FileServiceError(Exception):
    """Base exception raised by file upload and file storage services."""


class FileSizeExceededError(FileServiceError):
    """Raised when an uploaded file exceeds the configured size limit."""

    def __init__(self, size: int, max_size: int):
        self.size = size
        self.max_size = max_size
        super().__init__(
            f"File too large ({size} bytes). Max size: {max_size / 1024 / 1024:.1f}MB"
        )


class InvalidFileExtensionError(FileServiceError):
    """Raised when a file extension is not allowed."""

    def __init__(self, extension: str, allowed_extensions: set):
        self.extension = extension
        self.allowed_extensions = allowed_extensions
        super().__init__(
            f"File extension '{extension}' not allowed. Allowed: {', '.join(sorted(allowed_extensions))}"
        )


class InvalidMimeTypeError(FileServiceError):
    """Raised when a MIME type is not allowed."""

    def __init__(self, mime_type: str):
        self.mime_type = mime_type
        super().__init__(f"MIME type '{mime_type}' not allowed")


class MissingFilenameError(FileServiceError):
    """Raised when an uploaded file does not provide a filename."""

    def __init__(self):
        super().__init__("No filename provided")


class ServiceError(Exception):
    """Base service-layer exception."""


class ResourceNotFoundError(ServiceError):
    """Raised when a requested resource does not exist."""


class DuplicateResourceError(ServiceError):
    """Raised when a resource conflicts with an existing unique identity."""


class ConflictError(ServiceError):
    """Raised when the requested operation conflicts with current state."""


class ValidationError(ServiceError):
    """Raised when input validation fails."""


class ExternalAPIError(ServiceError):
    """Raised when an upstream API call fails."""


class ExternalAPIPaymentRequiredError(ExternalAPIError):
    """Raised when an upstream API requires a paid plan or quota upgrade."""


class AuthenticationRequiredError(ServiceError):
    """Raised when an operation requires an authenticated user."""


class PermissionDeniedError(ServiceError):
    """Raised when an operation is not permitted."""


class ServiceUnavailableError(ServiceError):
    """Raised when a dependency required to perform the operation is unavailable."""
