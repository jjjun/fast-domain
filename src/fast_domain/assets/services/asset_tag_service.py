"""Service layer for tag operations on generic assets."""

from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_tag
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

            if name is not None and name != tag.name:
                existing_tag = await self.tag_repo.get_by_name(name)
                if existing_tag and existing_tag.id != tag_id:
                    raise ValidationError("Tag with this name already exists")
                tag.name = name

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

            added_tags = []
            existing_tag_names = {tag.name for tag in asset.tags}

            for tag_name in tag_names:
                if not tag_name or not tag_name.strip():
                    raise ValidationError("Tag name cannot be empty")

                tag_name = tag_name.strip()
                if tag_name in existing_tag_names:
                    continue

                tag = await self.tag_repo.get_or_create(tag_name)
                asset.tags.append(tag)
                added_tags.append(serialize_asset_tag(tag))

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

            removed_count = len(asset.tags)
            asset.tags.clear()

            added_tags = []
            unique_tag_names = set()

            for tag_name in tag_names:
                if not tag_name or not tag_name.strip():
                    raise ValidationError("Tag name cannot be empty")

                tag_name = tag_name.strip()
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
