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
