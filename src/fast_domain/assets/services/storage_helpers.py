from __future__ import annotations

import shutil
from pathlib import Path

from fast_domain.config import config as fast_domain_config
from fast_domain.files import file_upload_service


def _resolve_existing_asset_path(*, upload_root: Path, storage_path: str) -> Path:
    full_path = upload_root / storage_path
    upload_root = upload_root.resolve()
    try:
        full_path = full_path.resolve()
        full_path.relative_to(upload_root)
    except (OSError, ValueError) as exc:
        raise ValueError("Asset storage path is outside upload root") from exc
    return full_path


def save_or_overwrite_asset_file(
    *,
    existing_path: str | None,
    upload_root: Path,
    group: str,
    filename: str,
    content: bytes | None = None,
    source_path: Path | None = None,
) -> tuple[str, int]:
    """Save bytes or move a source file into asset storage.

    Existing paths are overwritten in place when present. New paths are created
    under the configured asset upload group with a generated safe filename.
    """
    if (content is None) == (source_path is None):
        raise ValueError("Provide exactly one of content or source_path")

    if source_path is not None:
        size = source_path.stat().st_size
    else:
        size = len(content or b"")

    if existing_path:
        target = _resolve_existing_asset_path(
            upload_root=upload_root,
            storage_path=existing_path,
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        if source_path is not None:
            shutil.move(str(source_path), target)
        else:
            target.write_bytes(content or b"")
        return existing_path, size

    group_dir = fast_domain_config.files.resolve_upload_group_path(
        fast_domain_config.data_path,
        upload_kind="asset",
        group=group,
    )
    if group_dir is None:
        raise ValueError("Asset upload path is not configured")

    safe_filename = file_upload_service.generate_safe_filename(
        filename,
        f"assets_{group}",
    )
    target = Path(group_dir) / safe_filename
    relative_path = file_upload_service.get_relative_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if source_path is not None:
        shutil.move(str(source_path), target)
    else:
        target.write_bytes(content or b"")
    return relative_path, size
