from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    create_asset_response,
    item_response,
    list_response,
    message_item_response,
    raise_http_from_service_exception,
)
from fast_domain.assets.models.asset_item import (
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
)
from fast_domain.assets.schemas.asset_item import (
    AssetItemAudioCreateResponse,
    AssetItemDeleteResponse,
    AssetItemDetailResponse,
    AssetItemImageCreateResponse,
    AssetItemListResponse,
    AssetItemRestoreResponse,
    AssetItemUpdate,
    AssetItemUpdateResponse,
    AssetItemVideoCreateResponse,
    AssetSourceListResponse,
)
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_items
from fast_domain.assets.services.asset_delete_service import AsyncAssetDeleteService
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.asset_restore_service import AsyncAssetRestoreService
from fast_domain.assets.tag_names import normalize_asset_tag_names
from fast_domain.assets.upload_helpers import parse_meta_field
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config as fast_domain_config
from fast_domain.dependencies import pagination_params
from fast_domain.repom import build_order_by_query_depends

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


def asset_filter_params(
    ids: Optional[list[int]] = Query(
        None,
        description="Repeated asset item ids to read in one request. Repeat to match multiple ids with OR semantics, combined with every other filter by AND. At most 100 values. Duplicates are de-duplicated before querying. Ids that do not exist are silently absent from the response.",
    ),
    q: Optional[str] = Query(None, description="Filter by title or note"),
    type: Optional[AssetType] = Query(None, description="Filter by asset type"),
    license_status: Optional[AssetLicenseStatus] = Query(
        None, description="Filter by license review status"
    ),
    visibility: Optional[AssetVisibility] = Query(
        None, description="Filter by media delivery visibility"
    ),
    source: Optional[list[str]] = Query(
        None,
        description="Filter by registration origin. Repeat to match multiple origins with OR semantics. Not de-duplicated, since source matches a single column with no join. Combined with exclude_source by AND, so an origin present in both source and exclude_source is excluded.",
    ),
    exclude_source: Optional[list[str]] = Query(
        None,
        description="Exclude assets registered from these origins. Repeat to exclude multiple origins.",
    ),
    tags: Optional[list[str]] = Query(
        None,
        description="Repeated tag names. Multiple values use OR semantics. Matching is case-insensitive according to the asset tag normalization rule. Assets are de-duplicated by asset id before pagination, and total is the de-duplicated count before offset/limit.",
    ),
):
    raw_tags = [tag for tag in tags or [] if tag and tag.strip()]
    try:
        normalized_tags = normalize_asset_tag_names(raw_tags) if raw_tags else []
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    filtered_sources = [value for value in source or [] if value and value.strip()]
    deduplicated_ids = list(dict.fromkeys(ids)) if ids else []
    if len(deduplicated_ids) > 100:
        raise HTTPException(status_code=422, detail="ids accepts at most 100 values")
    return AssetItemFilterParams(
        q=q,
        type=type,
        license_status=license_status,
        visibility=visibility,
        source=filtered_sources or None,
        exclude_source=exclude_source,
        tags=normalized_tags or None,
        ids=deduplicated_ids or None,
    )


@router.get("/items", response_model=AssetItemListResponse)
async def read_asset_items(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(AssetItemRepository)),
    filter_params: AssetItemFilterParams = Depends(asset_filter_params),
    deleted_only: bool = Query(False, description="Return only soft-deleted assets"),
    session: AsyncSession = Depends(get_async_db_session),
):
    """List asset items."""
    repo = AssetItemRepository(session=session)
    filters = repo._build_filters(filter_params)
    find_options = {**pagination, **order_params}
    if deleted_only:
        filters.append(repo.model.deleted_at.is_not(None))
        find_options["include_deleted"] = True
    total = await repo.count(
        filters=filters or None,
        include_deleted=find_options.get("include_deleted", False),
    )
    records = await repo.find(
        filters=filters or None,
        options=AssetItemRepository.detail_load_options(),
        **find_options,
    )
    return list_response(serialize_asset_items(records), total=total)


@router.get("/sources", response_model=AssetSourceListResponse)
async def read_asset_sources(session: AsyncSession = Depends(get_async_db_session)):
    """List active asset registration sources for client-side filters."""
    source_counts = await AssetItemRepository(session=session).list_source_counts()
    return {
        "items": [{"value": source, "count": count} for source, count in source_counts]
    }


@router.get("/items/{item_id}", response_model=AssetItemDetailResponse)
async def read_asset_item(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Read one asset item."""
    try:
        return item_response(
            await AssetItemService(session=session).get_asset_detail(item_id)
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.put("/items/{item_id}", response_model=AssetItemUpdateResponse)
@router.patch("/items/{item_id}", response_model=AssetItemUpdateResponse)
async def update_asset_item(
    item_id: int,
    model_update: AssetItemUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update user-editable common asset fields."""
    try:
        asset = await AssetItemService(session=session).update_asset(
            item_id, model_update
        )
        return item_response(serialize_asset_item(asset))
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/items/{item_id}", response_model=AssetItemDeleteResponse)
async def delete_asset_item(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Soft-delete an asset item and run optional project-side cleanup."""
    relation_cleanup = fast_domain_config.assets.soft_delete_relation_cleanup
    try:
        deleted_item = await AsyncAssetDeleteService(
            session=session,
            relation_cleanup=(lambda asset_id: relation_cleanup(session, asset_id))
            if relation_cleanup is not None
            else None,
        ).soft_delete_asset(item_id)
    except Exception as exc:
        raise_http_from_service_exception(exc)
    if not deleted_item:
        raise HTTPException(status_code=404, detail="Asset item not found")
    return message_item_response(
        "Asset item deleted successfully", serialize_asset_item(deleted_item)
    )


@router.post("/items/{item_id}/restore", response_model=AssetItemRestoreResponse)
async def restore_asset_item(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Restore a soft-deleted asset item."""
    try:
        result = await AsyncAssetRestoreService(session=session).restore_asset(item_id)
    except Exception as exc:
        raise_http_from_service_exception(exc)
    if result.status == "not_found":
        raise HTTPException(status_code=404, detail="Asset item not found")
    if result.status == "skipped_not_deleted":
        raise HTTPException(status_code=400, detail="Asset item is not deleted")
    return message_item_response(
        "Asset item restored successfully", serialize_asset_item(result.asset)
    )


@router.post("/audios", response_model=AssetItemAudioCreateResponse)
async def create_asset_item_audio(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    duration_ms: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an audio file using the generic assets flow."""
    return await create_asset_response(
        asset_type="audio",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        duration_ms=duration_ms,
        visibility=visibility,
        source="admin",
    )


@router.post("/videos", response_model=AssetItemVideoCreateResponse)
async def create_asset_item_video(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    width: int = Form(0),
    height: int = Form(0),
    fps: int = Form(0),
    duration_ms: int = Form(0),
    codec: str = Form(""),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload a video file using the generic assets flow."""
    return await create_asset_response(
        asset_type="video",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        width=width,
        height=height,
        fps=fps,
        duration_ms=duration_ms,
        codec=codec,
        visibility=visibility,
        source="admin",
    )


@router.post("/images", response_model=AssetItemImageCreateResponse)
async def create_asset_item_image(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    width: int = Form(0),
    height: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an image file. Zero width or height triggers auto-detection."""
    return await create_asset_response(
        asset_type="image",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        width=width,
        height=height,
        visibility=visibility,
        source="admin",
    )
