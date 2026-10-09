from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
)
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.service_errors import raise_asset_service_error
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.exceptions import (
    DuplicateResourceError,
    ResourceNotFoundError,
    ServiceError,
)


class AssetItemService:
    """Async lifecycle service for common asset operations."""

    def __init__(
        self,
        asset_repo: Optional[AssetItemRepository] = None,
        session: Optional[AsyncSession] = None,
    ):
        self.session = session
        self.asset_repo = asset_repo or AssetItemRepository(AssetItemModel, session=session)

    async def get_asset_by_id(
        self,
        asset_id: int,
        *,
        include_deleted: bool = False,
        options: list | None = None,
    ) -> Optional[AssetItemModel]:
        return await self.asset_repo.get_by_id(
            asset_id,
            include_deleted=include_deleted,
            options=options,
        )

    async def get_asset_detail(
        self,
        asset_id: int,
        *,
        include_deleted: bool = False,
    ) -> Dict[str, Any]:
        asset = await self.get_asset_by_id(
            asset_id,
            include_deleted=include_deleted,
            options=AssetItemRepository.detail_load_options(),
        )
        if not asset:
            raise ResourceNotFoundError(f"Asset item {asset_id} not found")
        return serialize_asset_item(asset)

    async def list_assets(
        self,
        filter_params: Optional[AssetItemFilterParams],
        *,
        pagination: dict,
        order: dict,
        deleted_only: bool = False,
        include_count: bool = True,
    ) -> tuple[list[AssetItemModel], int | None]:
        filters = []
        find_options = {**pagination, **order}
        if deleted_only:
            filters.append(self.asset_repo.model.deleted_at.is_not(None))
            find_options["include_deleted"] = True
        total: int | None = None
        if include_count:
            total = await self.asset_repo.count(
                filters=filters or None,
                params=filter_params,
                include_deleted=find_options.get("include_deleted", False),
            )
        records = await self.asset_repo.find(
            params=filter_params,
            filters=filters or None,
            options=AssetItemRepository.detail_load_options(),
            **find_options,
        )
        return records, total

    async def update_asset(self, asset_id: int, update_model: Any) -> AssetItemModel:
        if self.session is None:
            raise ServiceError("Async session is required for asset updates")

        asset = await self.asset_repo.get_by_id(
            asset_id,
            options=AssetItemRepository.detail_load_options(),
        )
        if not asset:
            raise ResourceNotFoundError(f"Asset item {asset_id} not found")

        try:
            identity_type, identity_key = AssetIdentityService.build_identity_for_asset(asset)
            await AssetIdentityService.ensure_unique_identity(
                self.asset_repo,
                identity_type,
                identity_key,
                exclude_asset_id=asset.id,
                include_deleted=False,
            )

            if getattr(update_model, "title", None) is not None:
                asset.title = update_model.title.strip()

            if hasattr(update_model, "note") and update_model.note is not None:
                asset.note = update_model.note
            if hasattr(update_model, "visibility") and update_model.visibility is not None:
                asset.visibility = update_model.visibility
            if (
                hasattr(update_model, "license_status")
                and update_model.license_status is not None
            ):
                asset.license_status = update_model.license_status
            if (
                hasattr(update_model, "license_url")
                and update_model.license_url is not None
            ):
                asset.license_url = update_model.license_url
            if (
                hasattr(update_model, "license_note")
                and update_model.license_note is not None
            ):
                asset.license_note = update_model.license_note
            if (
                hasattr(update_model, "attribution")
                and update_model.attribution is not None
            ):
                asset.attribution = update_model.attribution

            asset.identity_type = identity_type
            asset.identity_key = identity_key

            await self.asset_repo.save(asset)
            await self.session.commit()
            return await self.asset_repo.get_by_id(
                asset_id,
                options=AssetItemRepository.detail_load_options(),
            )
        except Exception as exc:
            await self.session.rollback()
            if isinstance(exc, (ResourceNotFoundError, DuplicateResourceError, ServiceError)):
                raise
            raise_asset_service_error(__name__, "Failed to update asset", exc)
