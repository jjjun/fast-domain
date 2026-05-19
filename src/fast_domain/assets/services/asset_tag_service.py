"""Service layer for tag operations on generic assets."""

from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_tag
from fast_domain.assets.tag_names import (
    normalize_asset_tag_name,
    normalize_asset_tag_names,
)
from fast_domain.exceptions import ResourceNotFoundError, ServiceError, ValidationError


class AssetTagService:
    """Owns add/remove/read/update operations for asset tags."""

    def __init__(
        self,
        asset_repo: Optional[AssetItemRepository] = None,
        tag_repo: Optional[AssetItemTagRepository] = None,
        session: Optional[AsyncSession] = None,
    ):
        """Initialize the service with optional repositories and session."""
        self.session = session
        self.asset_repo = asset_repo or AssetItemRepository(AssetItemModel, session=session)
        self.tag_repo = tag_repo or AssetItemTagRepository(session=session)

    @staticmethod
    def _normalize_tag_name(name: str) -> str:
        try:
            return normalize_asset_tag_name(name)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    @staticmethod
    def _normalize_tag_names(names: list[str]) -> list[str]:
        try:
            return normalize_asset_tag_names(names)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    async def get_tag_detail(self, tag_id: int) -> Dict[str, Any]:
        tag = await self.tag_repo.get_by_id(tag_id)
        if not tag:
            raise ResourceNotFoundError(f"Tag with id {tag_id} not found")
        return serialize_asset_tag(tag)

    async def update_tag(
        self,
        tag_id: int,
        *,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        try:
            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            normalized_name = self._normalize_tag_name(name) if name is not None else None
            if normalized_name is not None and normalized_name != tag.name:
                existing_tag = await self.tag_repo.get_by_name(normalized_name)
                if existing_tag and existing_tag.id != tag_id:
                    raise ValidationError("Tag with this name already exists")
                tag.name = normalized_name

            await self.tag_repo.save(tag)
            return serialize_asset_tag(tag)
        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to update tag {tag_id}: {exc}") from exc

    async def delete_tag(self, tag_id: int) -> Dict[str, Any]:
        try:
            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            tag_dict = serialize_asset_tag(tag)
            await self.tag_repo.remove(tag)
            return tag_dict
        except ResourceNotFoundError:
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to delete tag {tag_id}: {exc}") from exc

    async def add_tags(
        self,
        asset_id: int,
        tag_names: list[str],
    ) -> Dict[str, Any]:
        """Add tags to an asset, creating missing tags as needed."""
        try:
            asset = await self.asset_repo.get_by_id(
                asset_id,
                options=AssetItemRepository.detail_load_options(),
            )
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            if not tag_names:
                raise ValidationError("tag_names is required and must not be empty")

            normalized_tag_names = self._normalize_tag_names(tag_names)
            added_tags = []
            existing_tag_names = {tag.name for tag in asset.tags}

            for tag_name in normalized_tag_names:
                if tag_name in existing_tag_names:
                    continue

                tag = await self.tag_repo.get_or_create(tag_name)
                asset.tags.append(tag)
                added_tags.append(serialize_asset_tag(tag))
                existing_tag_names.add(tag_name)

            await self.session.commit()

            return {
                "added_count": len(added_tags),
                "added_tags": added_tags,
                "asset": serialize_asset_item(asset),
            }
        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to add tags to asset {asset_id}: {exc}") from exc

    async def remove_tag(
        self,
        asset_id: int,
        tag_id: int,
    ) -> Dict[str, Any]:
        """Remove one tag association from an asset."""
        try:
            asset = await self.asset_repo.get_by_id(
                asset_id,
                options=AssetItemRepository.detail_load_options(),
            )
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            if tag not in asset.tags:
                raise ResourceNotFoundError(
                    f"Tag {tag_id} is not associated with asset {asset_id}"
                )

            asset.tags.remove(tag)
            await self.session.commit()

            return {
                "asset": serialize_asset_item(asset),
            }
        except ResourceNotFoundError:
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(
                f"Failed to remove tag {tag_id} from asset {asset_id}: {exc}"
            ) from exc

    async def bulk_remove_tags(
        self,
        pairs: list[dict[str, Any]],
    ) -> Dict[str, Any]:
        """Remove tag associations across multiple assets with partial success."""
        try:
            updated_items_by_id: dict[int, Dict[str, Any]] = {}
            failed_pairs: list[dict[str, Any]] = []

            for pair in pairs:
                asset_id = pair["asset_item_id"]
                tag_ids = list(dict.fromkeys(pair["tag_ids"]))
                asset = await self.asset_repo.get_by_id(
                    asset_id,
                    options=AssetItemRepository.detail_load_options(),
                )
                if not asset:
                    failed_pairs.append(
                        {
                            "asset_item_id": asset_id,
                            "tag_ids": tag_ids,
                            "reason": "asset_not_found",
                        }
                    )
                    continue

                asset_tags_by_id = {tag.id: tag for tag in asset.tags}
                removed_any = False

                for tag_id in tag_ids:
                    tag = await self.tag_repo.get_by_id(tag_id)
                    if not tag:
                        failed_pairs.append(
                            {
                                "asset_item_id": asset_id,
                                "tag_ids": [tag_id],
                                "reason": "tag_not_found",
                            }
                        )
                        continue
                    if tag_id not in asset_tags_by_id:
                        failed_pairs.append(
                            {
                                "asset_item_id": asset_id,
                                "tag_ids": [tag_id],
                                "reason": "tag_not_associated",
                            }
                        )
                        continue

                    asset.tags.remove(asset_tags_by_id[tag_id])
                    removed_any = True

                if removed_any:
                    updated_items_by_id[asset_id] = serialize_asset_item(asset)

            await self.session.commit()

            return {
                "updated_items": list(updated_items_by_id.values()),
                "failed_pairs": failed_pairs,
            }
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to bulk remove asset tags: {exc}") from exc

    async def set_tags(
        self,
        asset_id: int,
        tag_names: list[str],
    ) -> Dict[str, Any]:
        """Replace all tags on an asset with the provided tag names."""
        try:
            asset = await self.asset_repo.get_by_id(
                asset_id,
                options=AssetItemRepository.detail_load_options(),
            )
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            if tag_names is None:
                raise ValidationError("tag_names is required (use empty list to clear all tags)")

            normalized_tag_names = self._normalize_tag_names(tag_names)
            removed_count = len(asset.tags)
            asset.tags.clear()

            added_tags = []
            unique_tag_names = set()

            for tag_name in normalized_tag_names:
                if tag_name in unique_tag_names:
                    continue
                unique_tag_names.add(tag_name)

                tag = await self.tag_repo.get_or_create(tag_name)
                asset.tags.append(tag)
                added_tags.append(serialize_asset_tag(tag))

            await self.session.commit()

            return {
                "removed_count": removed_count,
                "added_count": len(added_tags),
                "tags": added_tags,
                "asset": serialize_asset_item(asset),
            }
        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to set tags for asset {asset_id}: {exc}") from exc
