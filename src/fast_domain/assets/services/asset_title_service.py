from pathlib import Path
from typing import Optional

from fastapi import UploadFile


class AssetTitleService:
    """Resolve safe non-empty titles for file-backed assets."""

    @staticmethod
    def resolve_upload_title(
        *,
        provided_title: Optional[str],
        file: UploadFile,
        asset_label: str,
    ) -> str:
        title = (provided_title or "").strip()
        if title:
            return title

        filename = (getattr(file, "filename", "") or "").strip()
        if filename:
            stem = Path(filename).stem.strip()
            if stem:
                return stem

        return f"Uploaded {asset_label}"

    @staticmethod
    def resolve_role_title(
        *,
        provided_title: Optional[str],
        parent_title: Optional[str],
        role_label: Optional[str],
        asset_label: str,
        general_role_labels: set[str] | None = None,
    ) -> str:
        title = (provided_title or "").strip()
        if title:
            return title

        parts: list[str] = []
        clean_parent_title = (parent_title or "").strip()
        if clean_parent_title:
            parts.append(clean_parent_title)

        clean_role_label = (role_label or "").strip()
        general_labels = {label.strip() for label in general_role_labels or set() if label.strip()}
        if clean_role_label and clean_role_label not in general_labels:
            parts.append(clean_role_label)

        clean_asset_label = (asset_label or "").strip()
        if clean_asset_label:
            parts.append(clean_asset_label)

        return " ".join(parts) if parts else "Asset"
