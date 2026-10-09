from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemRepository,
    SyncAssetItemRepository,
)
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.exceptions import ConflictError


@dataclass
class AssetRestoreResult:
    asset_id: int
    status: str
    asset: AssetItemModel | None = None


class AsyncAssetRestoreService:
    """Owns asset restore behavior for async callers."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.asset_repo = AssetItemRepository(session=session)

    async def restore_asset(self, asset_id: int) -> AssetRestoreResult:
        try:
            asset = await self.asset_repo.get_by_id(
                asset_id,
                include_deleted=True,
                options=AssetItemRepository.detail_load_options(),
            )
            if asset is None:
                return AssetRestoreResult(asset_id=asset_id, status="not_found")
            if not asset.is_deleted:
                return AssetRestoreResult(
                    asset_id=asset_id,
                    status="skipped_not_deleted",
                    asset=asset,
                )

            existing = await self.asset_repo.get_by_identity(
                asset.identity_type,
                asset.identity_key,
            )
            if existing is not None and existing.id != asset.id:
                raise ConflictError(
                    f"An active asset already has identity: "
                    f"{asset.identity_type}={asset.identity_key}"
                )

            asset.restore()
            await self.session.commit()
            return AssetRestoreResult(asset_id=asset_id, status="restored", asset=asset)
        except ConflictError:
            raise
        except Exception as exc:
            await self.session.rollback()
            raise_asset_service_error(__name__, "Failed to restore asset", exc)


class AssetRestoreService:
    """Owns asset restore behavior for sync callers such as Invoke tasks."""

    def __init__(self, session: Session):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)

    def restore_asset(self, asset_id: int) -> AssetRestoreResult:
        try:
            asset = self.asset_repo.get_by_id(asset_id, include_deleted=True)
            if asset is None:
                return AssetRestoreResult(asset_id=asset_id, status="not_found")
            if not asset.is_deleted:
                return AssetRestoreResult(
                    asset_id=asset_id,
                    status="skipped_not_deleted",
                    asset=asset,
                )

            existing = self.asset_repo.get_by_identity(
                asset.identity_type,
                asset.identity_key,
            )
            if existing is not None and existing.id != asset.id:
                raise ConflictError(
                    f"An active asset already has identity: "
                    f"{asset.identity_type}={asset.identity_key}"
                )

            asset.restore()
            self.session.commit()
            return AssetRestoreResult(asset_id=asset_id, status="restored", asset=asset)
        except ConflictError:
            raise
        except Exception as exc:
            self.session.rollback()
            raise_asset_service_error(__name__, "Failed to restore asset", exc)
