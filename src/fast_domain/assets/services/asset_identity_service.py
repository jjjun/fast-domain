import hashlib
from collections.abc import Iterable
from typing import BinaryIO, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.exceptions import DuplicateResourceError, ValidationError
from fast_domain.files.service import StagedUpload


class AssetIdentityService:
    """Build and validate asset identities for create/update/migration flows."""

    @classmethod
    async def build_file_identity_from_upload(
        cls,
        file: UploadFile,
    ) -> tuple[str, str]:
        if not file:
            raise ValidationError("file is required for file asset identity")

        hasher = hashlib.sha256()
        await file.seek(0)
        while chunk := await file.read(1024 * 1024):
            hasher.update(chunk)
        await file.seek(0)
        return "content_hash", hasher.hexdigest()

    @staticmethod
    def build_file_identity_from_staged_upload(staged: StagedUpload) -> tuple[str, str]:
        return "content_hash", staged.content_hash

    @classmethod
    def build_file_identity_from_bytes(cls, content: bytes) -> tuple[str, str]:
        if not content:
            raise ValidationError("content is required for file asset identity")
        return "content_hash", hashlib.sha256(content).hexdigest()

    @classmethod
    def build_youtube_identity(cls, video_id: str) -> tuple[str, str]:
        cleaned = (video_id or "").strip()
        if not cleaned:
            raise ValidationError("video_id is required for YouTube asset identity")
        return "video_id", cleaned

    @classmethod
    def build_link_identity(cls, url: str) -> tuple[str, str]:
        normalized = cls.normalize_url(url)
        if not normalized:
            raise ValidationError("url is required for link asset identity")
        return "normalized_url", normalized

    @classmethod
    def build_identity_for_asset(cls, asset: AssetItemModel) -> tuple[str, str]:
        if asset.type in {AssetType.AUDIO, AssetType.IMAGE, AssetType.VIDEO}:
            if asset.identity_type and asset.identity_key:
                return asset.identity_type, asset.identity_key
            raise ValidationError("file asset identity must be assigned before save")

        if asset.type == AssetType.YOUTUBE and asset.youtube:
            return cls.build_youtube_identity(asset.youtube.video_id)

        if asset.type == AssetType.LINK and asset.link:
            return cls.build_link_identity(asset.link.url)

        raise ValidationError(f"Unsupported asset type for identity: {asset.type.value}")

    @staticmethod
    def find_existing_asset(
        session: Session,
        *,
        identity_type: str,
        identity_key: str,
        type: AssetType | None = None,
        include_deleted: bool = False,
    ) -> AssetItemModel | None:
        stmt = (
            select(AssetItemModel)
            .options(
                selectinload(AssetItemModel.youtube),
                selectinload(AssetItemModel.link),
            )
            .where(
                AssetItemModel.identity_type == identity_type,
                AssetItemModel.identity_key == identity_key,
            )
        )
        if type is not None:
            stmt = stmt.where(AssetItemModel.type == type)
        if not include_deleted:
            stmt = stmt.where(AssetItemModel.deleted_at.is_(None))
        return session.execute(stmt).scalars().first()

    @staticmethod
    def find_existing_assets(
        session: Session,
        identities: Iterable[tuple[str, str]],
        *,
        type: AssetType | None = None,
        include_deleted: bool = False,
    ) -> dict[tuple[str, str], AssetItemModel]:
        identities_by_type: dict[str, set[str]] = {}
        for identity_type, identity_key in identities:
            identities_by_type.setdefault(identity_type, set()).add(identity_key)

        existing_by_identity: dict[tuple[str, str], AssetItemModel] = {}
        for identity_type, identity_keys in identities_by_type.items():
            stmt = (
                select(AssetItemModel)
                .options(
                    selectinload(AssetItemModel.youtube),
                    selectinload(AssetItemModel.link),
                )
                .where(
                    AssetItemModel.identity_type == identity_type,
                    AssetItemModel.identity_key.in_(identity_keys),
                )
                .order_by(AssetItemModel.id.asc())
            )
            if type is not None:
                stmt = stmt.where(AssetItemModel.type == type)
            if not include_deleted:
                stmt = stmt.where(AssetItemModel.deleted_at.is_(None))

            for asset in session.execute(stmt).scalars():
                identity = (asset.identity_type, asset.identity_key)
                existing_by_identity.setdefault(identity, asset)

        return existing_by_identity

    @classmethod
    async def ensure_unique_identity(
        cls,
        asset_repo,
        identity_type: str,
        identity_key: str,
        *,
        exclude_asset_id: Optional[int] = None,
        include_deleted: bool = True,
    ) -> None:
        existing = await asset_repo.get_by_identity(
            identity_type=identity_type,
            identity_key=identity_key,
            include_deleted=include_deleted,
        )
        if existing and existing.id != exclude_asset_id:
            raise DuplicateResourceError(
                f"Asset identity already exists: {identity_type}={identity_key}"
            )

    @classmethod
    def ensure_unique_identity_in_session(
        cls,
        session,
        model_cls,
        identity_type: str,
        identity_key: str,
        *,
        exclude_asset_id: Optional[int] = None,
    ) -> None:
        existing = session.query(model_cls).filter(
            model_cls.identity_type == identity_type,
            model_cls.identity_key == identity_key,
        ).first()
        if existing and existing.id != exclude_asset_id:
            raise DuplicateResourceError(
                f"Asset identity already exists: {identity_type}={identity_key}"
            )

    @staticmethod
    def normalize_url(url: str) -> str:
        if not url or not url.strip():
            return ""

        parts = urlsplit(url.strip())
        scheme = (parts.scheme or "https").lower()
        netloc = parts.netloc.lower()
        path = parts.path or "/"
        if path != "/" and path.endswith("/"):
            path = path[:-1]

        query_items = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=False)
            if not key.lower().startswith("utm_")
        ]
        query = urlencode(query_items)
        return urlunsplit((scheme, netloc, path, query, ""))

    @staticmethod
    def _update_hasher_from_stream(hasher: "hashlib._Hash", handle: BinaryIO) -> None:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
