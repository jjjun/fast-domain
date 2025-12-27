"""Local filesystem storage implementation."""
from __future__ import annotations

from pathlib import Path

from .base import Storage


class LocalStorage(Storage):
    """Store files on the local filesystem."""

    def save(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def delete(self, path: Path) -> bool:
        if path.exists():
            path.unlink()
            return True
        return False

    def exists(self, path: Path) -> bool:
        return path.exists()


__all__ = ["LocalStorage"]
