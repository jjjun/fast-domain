from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import InstrumentedAttribute

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.services.file_delete import (
    DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
    unlink_with_retry,
)
from fast_domain.assets.services.storage_helpers import default_upload_root
from fast_domain.config import config as fast_domain_config
from fast_domain.files.paths import resolve_within_root


@dataclass(frozen=True)
class StoragePathColumn:
    model: type
    column: InstrumentedAttribute
    asset_types: frozenset[AssetType]
    relationship_name: str | None = None


STORAGE_PATH_COLUMNS: tuple[StoragePathColumn, ...] = (
    StoragePathColumn(
        model=AssetItemModel,
        column=AssetItemModel.storage_path,
        asset_types=frozenset({AssetType.AUDIO, AssetType.VIDEO, AssetType.IMAGE}),
    ),
    StoragePathColumn(
        model=AssetItemYoutubeModel,
        column=AssetItemYoutubeModel.thumbnail_storage_path,
        asset_types=frozenset({AssetType.YOUTUBE}),
        relationship_name="youtube",
    ),
    StoragePathColumn(
        model=AssetItemYoutubeModel,
        column=AssetItemYoutubeModel.download_storage_path,
        asset_types=frozenset({AssetType.YOUTUBE}),
        relationship_name="youtube",
    ),
    StoragePathColumn(
        model=AssetItemYoutubeModel,
        column=AssetItemYoutubeModel.download_audio_storage_path,
        asset_types=frozenset({AssetType.YOUTUBE}),
        relationship_name="youtube",
    ),
    StoragePathColumn(
        model=AssetItemYoutubeModel,
        column=AssetItemYoutubeModel.download_video_storage_path,
        asset_types=frozenset({AssetType.YOUTUBE}),
        relationship_name="youtube",
    ),
    StoragePathColumn(
        model=AssetItemLinkModel,
        column=AssetItemLinkModel.screenshot_storage_path,
        asset_types=frozenset({AssetType.LINK}),
        relationship_name="link",
    ),
)


def iter_referenced_storage_paths(session: Session) -> Iterator[str]:
    """Yield unique storage paths referenced by active assets."""
    seen: set[str] = set()
    for path_column in STORAGE_PATH_COLUMNS:
        query = session.query(path_column.column)
        if path_column.model is AssetItemModel:
            query = query.filter(AssetItemModel.deleted_at.is_(None))
        else:
            query = query.join(
                AssetItemModel,
                AssetItemModel.id == path_column.model.asset_item_id,
            ).filter(AssetItemModel.deleted_at.is_(None))
        query = query.filter(
            path_column.column.is_not(None),
            path_column.column != "",
        ).order_by(path_column.column.asc())
        for (storage_path,) in query.all():
            if storage_path and storage_path not in seen:
                seen.add(storage_path)
                yield storage_path


@dataclass
class AssetPurgeResult:
    asset_id: int
    status: str
    file_deleted: bool = False


class AssetPurgeService:
    """Find and permanently purge soft-deleted assets after the retention window.

    This service intentionally stays asset-centric. It hard deletes the asset row
    and owned file, and relies on DB-level cascade for project-side relations.
    Domain-specific cleanup belongs to logical delete flows in the consumer domain.
    """

    def __init__(
        self,
        session: Session,
        *,
        retention_days: Optional[int] = None,
        upload_root: Optional[Path] = None,
        relation_cleanup: Optional[Callable[[int], None]] = None,
        file_delete_retry_attempts: int = DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
        file_delete_retry_delay_seconds: float = DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
    ):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)
        self.retention_days = (
            retention_days
            if retention_days is not None
            else int(getattr(fast_domain_config.assets, "purge_retention_days", 3))
        )
        self.upload_root = (
            upload_root
            if upload_root is not None
            else default_upload_root(fast_domain_config)
        )
        self.relation_cleanup = relation_cleanup
        self.file_delete_retry_attempts = max(1, file_delete_retry_attempts)
        self.file_delete_retry_delay_seconds = max(0.0, file_delete_retry_delay_seconds)

    def build_cutoff(self, *, now: Optional[datetime] = None) -> datetime:
        """Build a UTC cutoff, treating naive ``now`` values as UTC."""
        current = now if now is not None else datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        else:
            current = current.astimezone(timezone.utc)
        return current - timedelta(days=self.retention_days)

    def list_candidate_ids(
        self,
        *,
        now: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> list[int]:
        return self.asset_repo.list_purge_candidate_ids(
            deleted_before=self.build_cutoff(now=now),
            limit=limit,
        )

    def purge_asset(self, asset_id: int) -> AssetPurgeResult:
        try:
            asset = self.asset_repo.get_by_id(
                asset_id,
                include_deleted=True,
                options=SyncAssetItemRepository.detail_load_options(include_tags=False),
            )
            if asset is None:
                return AssetPurgeResult(asset_id=asset_id, status="already_purged")
            if not asset.is_deleted:
                return AssetPurgeResult(asset_id=asset_id, status="skipped_not_deleted")

            if self.relation_cleanup is not None:
                self.relation_cleanup(asset_id)

            file_deleted = self._delete_file_if_needed(asset)
            self.session.delete(asset)
            self.session.commit()
            return AssetPurgeResult(
                asset_id=asset_id,
                status="purged",
                file_deleted=file_deleted,
            )
        except Exception as exc:
            self.session.rollback()
            raise_asset_service_error(__name__, "Failed to purge asset", exc)

    def purge_candidates(
        self,
        *,
        now: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> list[AssetPurgeResult]:
        return [
            self.purge_asset(asset_id)
            for asset_id in self.list_candidate_ids(now=now, limit=limit)
        ]

    def _delete_file_if_needed(self, asset: AssetItemModel) -> bool:
        file_deleted = False
        storage_paths: list[str] = []
        seen_paths: set[str] = set()
        for path_column in STORAGE_PATH_COLUMNS:
            if asset.type not in path_column.asset_types:
                continue
            owner = (
                asset
                if path_column.relationship_name is None
                else getattr(asset, path_column.relationship_name, None)
            )
            if owner is None:
                continue
            storage_path = getattr(owner, path_column.column.key, None)
            if storage_path and storage_path not in seen_paths:
                storage_paths.append(storage_path)
                seen_paths.add(storage_path)

        for storage_path in storage_paths:
            if self._delete_single_file(storage_path):
                file_deleted = True

        return file_deleted

    def _delete_single_file(self, storage_path: str) -> bool:
        """Delete a single file by storage path. Returns True if deleted."""
        if not storage_path:
            return False
        if self._is_referenced_by_active_asset(storage_path):
            return False

        file_path = Path(storage_path)
        if not file_path.is_absolute():
            file_path = self.upload_root / storage_path

        upload_root = self.upload_root.resolve()
        try:
            file_path = resolve_within_root(upload_root, file_path)
        except (OSError, ValueError):
            return False

        if not file_path.exists():
            return False

        self._unlink_with_retry(file_path)
        return True

    def _is_referenced_by_active_asset(self, storage_path: str) -> bool:
        """Return whether an active asset row still points to this stored path."""
        for path_column in STORAGE_PATH_COLUMNS:
            query = self.session.query(path_column.model)
            filters = [path_column.column == storage_path]
            if path_column.model is AssetItemModel:
                filters.append(AssetItemModel.deleted_at.is_(None))
            else:
                query = query.join(
                    AssetItemModel,
                    AssetItemModel.id == path_column.model.asset_item_id,
                )
                filters.append(AssetItemModel.deleted_at.is_(None))
            if query.filter(*filters).first() is not None:
                return True
        return False

    def _unlink_with_retry(self, file_path: Path) -> None:
        """Retry transient Windows file locks before surfacing the delete error."""
        unlink_with_retry(
            file_path,
            attempts=self.file_delete_retry_attempts,
            delay_seconds=self.file_delete_retry_delay_seconds,
        )
