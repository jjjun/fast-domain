from typing import Any, Optional

from fastapi import UploadFile

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies import StrategyFactory
from fast_domain.assets.services.asset_verification_dispatcher import AssetVerificationDispatcher
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError


class AssetCreateService:
    """Async creation service for generic asset types."""

    def __init__(self, session: Optional[AsyncSession] = None):
        self.session = session
        self.asset_repo = AssetItemRepository(AssetItemModel, session=session)

    async def create_asset(self, asset_type: str, **kwargs: Any):
        if self.session is None:
            raise ServiceError("Async session is required for asset creation")

        strategy = StrategyFactory.get_strategy(asset_type)

        try:
            asset = await strategy.create_asset(service=self, **kwargs)
            await AssetVerificationDispatcher.enqueue_after_create(asset)
            return asset
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except (ValidationError, DuplicateResourceError, ServiceError):
            raise
        except Exception as exc:
            raise ServiceError(f"Failed to create {asset_type} asset: {exc}") from exc

    async def create_asset_detail(self, asset_type: str, **kwargs: Any) -> dict[str, Any]:
        asset = await self.create_asset(asset_type, **kwargs)
        return serialize_asset_item(asset)

    async def create_file_backed_asset(
        self,
        *,
        strategy: Any,
        asset_type: AssetType,
        asset_label: str,
        verification_status: AssetVerificationStatus,
        file: UploadFile,
        group: str | None,
        title: str | None,
        note: str,
        metadata: dict[str, Any] | None,
        type_data: dict[str, Any],
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        source: str = "",
    ) -> AssetItemModel:
        from fast_domain.files import file_upload_service

        if self.session is None:
            raise ServiceError("Async session is required for asset creation")
        if not file:
            raise ValidationError(f"file is required for {asset_type.value} asset")

        resolved_title = AssetTitleService.resolve_upload_title(
            provided_title=title,
            file=file,
            asset_label=asset_label,
        )
        resolved_metadata = metadata or {}
        identity_type, identity_key = await AssetIdentityService.build_file_identity_from_upload(file)
        await AssetIdentityService.ensure_unique_identity(
            self.asset_repo,
            identity_type,
            identity_key,
        )

        prepared_data = await strategy.prepare_file_backed_create_data(
            title=resolved_title,
            file=file,
            type_data=dict(type_data),
        )
        strategy.validate_create(prepared_data)

        file_path = None
        try:
            file_info = await file_upload_service.upload_file(
                file=file,
                upload_kind="asset",
                group=group,
            )
            file_path = file_info["file_path"]

            prepared_data = strategy.finalize_file_backed_create_data(
                prepared_data,
                file_info=file_info,
            )
            detail_model = strategy.build_detail_model(prepared_data)
            asset_item = AssetItemModel(
                title=resolved_title,
                type=asset_type,
                identity_type=identity_type,
                identity_key=identity_key,
                meta=resolved_metadata,
                storage_path=file_info["relative_path"],
                size_bytes=file_info["file_size"],
                note=note,
                verification_status=verification_status,
                visibility=visibility,
                source=source,
            )
            return await strategy._persist_asset_with_detail(
                service=self,
                asset_item=asset_item,
                detail_model=detail_model,
            )
        except Exception as exc:
            await strategy._rollback_with_optional_cleanup(
                service=self,
                exc=exc,
                message=f"Failed to create {asset_type.value} asset",
                cleanup=((lambda: file_upload_service.delete_file(file_path)) if file_path else None),
            )
