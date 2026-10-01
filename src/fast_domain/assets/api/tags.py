from typing import Optional

from fastapi import APIRouter, Depends, Query
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    item_response,
    list_response,
    message_item_response,
    raise_http_from_service_exception,
)
from fast_domain.assets.repositories.asset_item_tag import (
    AssetItemTagFilterParams,
    AssetItemTagRepository,
)
from fast_domain.assets.schemas.asset_item import (
    AddTagsRequest,
    AddTagsResponse,
    AssetItemTagCreate,
    AssetItemTagCreateResponse,
    AssetItemTagDeleteResponse,
    AssetItemTagDetailResponse,
    AssetItemTagListResponse,
    AssetItemTagUpdate,
    AssetItemTagUpdateResponse,
    BulkAssetTagMutationResponse,
    BulkRemoveAssetTagsRequest,
    RemoveTagResponse,
)
from fast_domain.assets.serializers import serialize_asset_tag
from fast_domain.assets.services.asset_tag_service import AssetTagService
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import create_endpoint
from fast_domain.repom import build_order_by_query_depends

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


def tag_filter_params(
    name: Optional[str] = Query(
        None, max_length=256, description="Filter by tag name"
    ),
):
    return AssetItemTagFilterParams(name=name)


@router.get("/tags", response_model=AssetItemTagListResponse)
async def read_tags(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(AssetItemTagRepository)),
    filter_params: AssetItemTagFilterParams = Depends(tag_filter_params),
    session: AsyncSession = Depends(get_async_db_session),
):
    """List tags."""
    records = await AssetItemTagRepository(session=session).find(
        params=filter_params, **pagination, **order_params
    )
    return list_response([serialize_asset_tag(record) for record in records])


@router.get("/tags/{tag_id}", response_model=AssetItemTagDetailResponse)
async def read_tag(tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Read one tag."""
    try:
        return item_response(
            await AssetTagService(session=session).get_tag_detail(tag_id)
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/tags", response_model=AssetItemTagCreateResponse)
@create_endpoint(AssetItemTagRepository, unique_fields=["name"])
async def create_tag(
    payload: AssetItemTagCreate, session: AsyncSession = Depends(get_async_db_session)
):
    """Create a tag."""
    pass


@router.put("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
@router.patch("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
async def update_tag(
    tag_id: int,
    payload: AssetItemTagUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update a tag."""
    try:
        return item_response(
            await AssetTagService(session=session).update_tag(tag_id, name=payload.name)
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/tags/{tag_id}", response_model=AssetItemTagDeleteResponse)
async def delete_tag(
    tag_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete a tag."""
    try:
        tag = await AssetTagService(session=session).delete_tag(tag_id)
        return message_item_response("Tag deleted successfully", tag)
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/items/{item_id}/tags", response_model=AddTagsResponse)
async def add_tags_to_asset(
    item_id: int,
    payload: AddTagsRequest,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Add tags to an asset, creating missing tags when needed."""
    try:
        result = await AssetTagService(session=session).add_tags(
            item_id, payload.tag_names
        )
        return {
            "message": f"Added {result['added_count']} tag(s) to asset",
            "added_tags": result["added_tags"],
            "item": result["asset"],
        }
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/tags/bulk-remove", response_model=BulkAssetTagMutationResponse)
async def bulk_remove_tags_from_assets(
    payload: BulkRemoveAssetTagsRequest,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Remove tag associations across multiple assets with partial success."""
    try:
        return await AssetTagService(session=session).bulk_remove_tags(
            [pair.model_dump() for pair in payload.pairs]
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/items/{item_id}/tags/{tag_id}", response_model=RemoveTagResponse)
async def remove_tag_from_asset(
    item_id: int, tag_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Remove one tag from an asset."""
    try:
        result = await AssetTagService(session=session).remove_tag(item_id, tag_id)
        return message_item_response(
            "Tag removed from asset successfully", result["asset"]
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)
