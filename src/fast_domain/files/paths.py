"""The rule that keeps a stored path inside the upload root."""

from __future__ import annotations

from pathlib import Path


def resolve_within_root(root: Path, path: Path) -> Path:
    """Resolve ``path`` and return it when it is ``root`` or lies below ``root``.

    The caller resolves ``root`` and joins a relative stored path onto its root
    before the call. Callers differ in both steps (which form of the root a
    relative path is joined onto, and what a failure to resolve the root means),
    so neither step belongs here.

    ``path`` does not have to exist. The comparison is made between whole path
    segments, so a sibling directory whose name starts with the root's name is
    outside the root.

    Raises:
        ValueError: The resolved path is not ``root`` and is not below it.

    An error from resolving ``path`` itself is raised unchanged: ``OSError``, or
    ``ValueError`` for a path that the platform cannot represent.
    """
    resolved = path.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("storage_path resolves outside upload root") from exc
    return resolved
