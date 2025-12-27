"""Storage interface definitions for file handling."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class Storage(Protocol):
    """Protocol for storage backends used by FileUploadService."""

    def save(self, path: Path, data: bytes) -> None:
        """Persist ``data`` to ``path`` synchronously."""

    def delete(self, path: Path) -> bool:
        """Remove the file at ``path`` if it exists.

        Returns:
            True if the file was deleted, False otherwise.
        """

    def exists(self, path: Path) -> bool:
        """Return True if the given path exists."""


__all__ = ["Storage"]
