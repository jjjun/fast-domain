import json
from typing import Optional
from fastapi import APIRouter, Query, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from repom.database import get_async_db_session
from fast_domain.config import config as fast_domain_config
from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.repositories.asset_item import (
    AssetItemRepository,
    AssetItemFilterParams
)
from fast_domain.assets.repositories.asset_item_tag import (
    AssetItemTagRepository,
    AssetItemTagFilterParams
)
from fast_domain.assets.serializers import (
    serialize_asset_item,
    serialize_asset_items,
    serialize_asset_tag,
)
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.asset_delete_service import AsyncAssetDeleteService
from fast_domain.assets.services.asset_tag_service import AssetTagService
from fast_domain.exceptions import ResourceNotFoundError, ValidationError, ServiceError, DuplicateResourceError
from fast_domain.exceptions import FileServiceError
from fast_domain.decorators import (
    create_endpoint,
)
from fast_domain.schemas import (
    ListResponse,
    ItemResponse,
    UpdateResponse,
)
from fast_domain.assets.schemas.asset_item import (
    AssetItemTypedUpdate,
    AssetItemTagCreate,
    AssetItemTagUpdate,
    AddTagsRequest,
    AssetItemListResponse,
    AssetItemDetailResponse,
    AssetItemAudioCreateResponse,
    AssetItemVideoCreateResponse,
    AssetItemImageCreateResponse,
    AssetItemYoutubeCreate,
    AssetItemYoutubeCreateResponse,
    AssetItemLinkCreate,
    AssetItemLinkCreateResponse,
    AssetItemUpdateResponse,
    AssetItemDeleteResponse,
    AddTagsResponse,
    RemoveTagResponse,
    AssetItemTagListResponse,
    AssetItemTagDetailResponse,
    AssetItemTagCreateResponse,
    AssetItemTagUpdateResponse,
    AssetItemTagDeleteResponse,
)
from fast_domain.dependencies import (
    pagination_params,
    order_by_params,
    update_model_fields,
)

router = APIRouter(prefix="/assets", tags=["assets"])


# =============================================================================
# Helper Functions
# =============================================================================

def parse_meta_field(meta: str) -> dict:
    """Parse meta field from JSON string."""
    try:
        parsed = json.loads(meta) if meta else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="meta must be a JSON object string") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="meta must be a JSON object string")
    return parsed


async def create_asset_response(
    asset_type: str,
    session: AsyncSession,
    **kwargs
) -> dict:
    """
    Common logic for creating assets using Strategy Pattern.

    Args:
        asset_type: Type of asset (audio, video, youtube)
        session: AsyncSession instance
        **kwargs: Arguments to pass to asset creation service

    Returns:
        Dictionary with created asset item

    Raises:
        HTTPException: On validation, duplicate, or service errors
    """
    service = AssetCreateService(session=session)

    try:
        asset_item = await service.create_asset(asset_type=asset_type, **kwargs)
        return {"item": serialize_asset_item(asset_item)}
    except FileServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DuplicateResourceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# =============================================================================
# Filter Params
# =============================================================================

def asset_filter_params(
    title: Optional[str] = Query(None, description="フィルタリングするタイトル"),
    type: Optional[str] = Query(None, description="フィルタリングするタイプ"),
):
    return AssetItemFilterParams(
        title=title,
        type=type,
    )


@router.get("/items", response_model=AssetItemListResponse)
async def read_asset_items(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: AssetItemFilterParams = Depends(asset_filter_params),
    session: AsyncSession = Depends(get_async_db_session),
):
    """アセット一覧取得"""
    repo = AssetItemRepository(session=session)
    records = await repo.find(params=filter_params, **pagination, **order_params)
    return {"items": serialize_asset_items(records), "total": None}


@router.get("/items/{item_id}", response_model=AssetItemDetailResponse)
async def read_asset_item(item_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """アセット詳細取得"""
    service = AssetItemService(session=session)

    try:
        return {"item": await service.get_asset_detail(item_id)}
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/items/{item_id}", response_model=AssetItemUpdateResponse)
@router.patch("/items/{item_id}", response_model=AssetItemUpdateResponse)
async def update_asset_item(
    item_id: int,
    model_update: AssetItemTypedUpdate,
    session: AsyncSession = Depends(get_async_db_session)
):
    """アセット更新（Strategy Pattern使用）

    Note: CREATE は型別エンドポイント（/audios, /videos, /youtubes）を使用してください。
    UPDATE は全タイプ共通でこのエンドポイントを使用します。

    理由:
    - CREATE: ファイルアップロードや型固有の初期化処理が必要なため、専用エンドポイントが適切
    - UPDATE: 既存リソースの部分更新は共通パターンで、Strategy Pattern で型別処理を吸収できる

    type フィールドに応じて、更新可能なフィールドが異なります:
    - audio: duration_ms, note
    - video: width, height, fps, duration_ms, codec, note
    - voice: actor_name, character_name, text, duration_ms, note
    - image: width, height, note
    - youtube: video_id, youtube_url, channel_name, duration_ms, thumbnail_url, note
    """
    service = AssetItemService(session=session)

    try:
        asset = await service.update_asset(item_id, model_update)
        return {"item": serialize_asset_item(asset)}
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DuplicateResourceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/items/{item_id}", response_model=AssetItemDeleteResponse)
async def delete_asset_item(item_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Soft-delete an asset item and run optional project-side cleanup."""
    service = AssetItemService(session=session)
    relation_cleanup = fast_domain_config.assets.soft_delete_relation_cleanup

    try:
        item_dict = await service.get_asset_detail(item_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    delete_service = AsyncAssetDeleteService(
        session=session,
        relation_cleanup=(
            (lambda asset_id: relation_cleanup(session, asset_id))
            if relation_cleanup is not None
            else None
        ),
    )

    try:
        deleted_item = await delete_service.soft_delete_asset(item_id)
    except ServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not deleted_item:
        raise HTTPException(status_code=404, detail="Asset item not found")

    return {"message": "Asset item deleted successfully", "item": item_dict}


@router.post("/audios", response_model=AssetItemAudioCreateResponse)
async def create_asset_item_audio(
    file: UploadFile = File(...),
    title: str = Form(...),
    duration_ms: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an audio file using Strategy Pattern."""
    meta_data = parse_meta_field(meta)

    return await create_asset_response(
        asset_type="audio",
        session=session,
        title=title,
        note=note,
        metadata=meta_data,
        file=file,
        duration_ms=duration_ms,
    )


@router.post("/videos", response_model=AssetItemVideoCreateResponse)
async def create_asset_item_video(
    file: UploadFile = File(...),
    title: str = Form(...),
    width: int = Form(0),
    height: int = Form(0),
    fps: int = Form(0),
    duration_ms: int = Form(0),
    codec: str = Form(""),
    note: str = Form(""),
    meta: str = Form("{}"),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload a video file using Strategy Pattern."""
    meta_data = parse_meta_field(meta)

    return await create_asset_response(
        asset_type="video",
        session=session,
        title=title,
        note=note,
        metadata=meta_data,
        file=file,
        width=width,
        height=height,
        fps=fps,
        duration_ms=duration_ms,
        codec=codec,
    )


@router.post("/images", response_model=AssetItemImageCreateResponse)
async def create_asset_item_image(
    file: UploadFile = File(...),
    title: str = Form(...),
    width: int = Form(0),
    height: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an image file using Strategy Pattern.

    画像の width/height を 0 にすると、ファイルから自動検出されます。
    """
    meta_data = parse_meta_field(meta)

    return await create_asset_response(
        asset_type="image",
        session=session,
        title=title,
        note=note,
        metadata=meta_data,
        file=file,
        width=width,
        height=height,
    )


@router.post("/youtubes", response_model=AssetItemYoutubeCreateResponse)
async def create_asset_item_youtube(
    request: AssetItemYoutubeCreate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Register a YouTube video using Strategy Pattern.

    タイトルを省略すると、YouTube Data API v3 から自動取得されます。
    API key が設定されていない場合は、video_id をタイトルとして使用します。
    """
    return await create_asset_response(
        asset_type="youtube",
        session=session,
        title=request.title,
        note=request.note,
        metadata=request.meta,
        youtube_url=request.youtube_url,
    )


@router.post("/links", response_model=AssetItemLinkCreateResponse)
async def create_asset_item_link(
    request: AssetItemLinkCreate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Register a link asset using Strategy Pattern."""
    return await create_asset_response(
        asset_type="link",
        session=session,
        title=request.title,
        note=request.note,
        metadata=request.meta,
        url=request.url,
        link_type=request.link_type,
        site_name=request.site_name,
        description=request.description,
    )


# =============================================================================
# AssetItemTag Endpoints
# =============================================================================


def tag_filter_params(
    name: Optional[str] = Query(None, description="フィルタリングするタグ名"),
):
    return AssetItemTagFilterParams(name=name)


@router.get("/tags", response_model=AssetItemTagListResponse)
async def read_tags(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: AssetItemTagFilterParams = Depends(tag_filter_params),
    session: AsyncSession = Depends(get_async_db_session),
):
    """タグ一覧取得"""
    repo = AssetItemTagRepository(session=session)
    filters = repo._build_filters(filter_params)
    if order_params.get("order_by") is None:
        order_params["order_by"] = repo.model.name.asc()
    records = await repo.find(filters=filters, **pagination, **order_params)
    return {
        "items": [serialize_asset_tag(record) for record in records],
        "total": None,
    }


@router.get("/tags/{tag_id}", response_model=AssetItemTagDetailResponse)
async def read_tag(tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """タグ詳細取得"""
    repo = AssetItemTagRepository(session=session)
    tag = await repo.get_by_id(tag_id)

    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    return {"item": serialize_asset_tag(tag)}


@router.post("/tags", response_model=AssetItemTagCreateResponse)
@create_endpoint(AssetItemTagRepository, unique_fields=["name"])
async def create_tag(payload: AssetItemTagCreate, session: AsyncSession = Depends(get_async_db_session)):
    """タグ作成"""
    pass


@router.put("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
@router.patch("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
async def update_tag(tag_id: int, payload: AssetItemTagUpdate, session: AsyncSession = Depends(get_async_db_session)):
    """タグ更新"""
    repo = AssetItemTagRepository(session=session)
    tag = await repo.get_by_id(tag_id)

    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    # タグ名の重複チェック（更新の場合）
    if payload.name and payload.name != tag.name:
        existing_tag = await repo.get_by_name(payload.name)
        if existing_tag and existing_tag.id != tag_id:
            raise HTTPException(status_code=400, detail="Tag with this name already exists")

    update_model_fields(tag, payload)
    await repo.save(tag)

    return {"item": serialize_asset_tag(tag)}


@router.delete("/tags/{tag_id}", response_model=AssetItemTagDeleteResponse)
async def delete_tag(tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """タグ削除"""
    repo = AssetItemTagRepository(session=session)
    tag = await repo.get_by_id(tag_id)

    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    tag_dict = serialize_asset_tag(tag)
    await repo.remove(tag)

    return {"message": "Tag deleted successfully", "item": tag_dict}


# =============================================================================
# AssetItem - Tag 関連付け Endpoints
# =============================================================================

@router.post("/items/{item_id}/tags", response_model=AddTagsResponse)
async def add_tags_to_asset(item_id: int, payload: AddTagsRequest, session: AsyncSession = Depends(get_async_db_session)):
    """
    アセットにタグを追加

    タグが存在しない場合は自動的に作成されます。
    既に関連付けられているタグは無視されます。
    """
    tag_service = AssetTagService(session=session)

    try:
        result = await tag_service.add_tags(item_id, payload.tag_names)
        return {
            "message": f"Added {result['added_count']} tag(s) to asset",
            "added_tags": result["added_tags"],
            "item": result["asset"],
        }
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/items/{item_id}/tags/{tag_id}", response_model=RemoveTagResponse)
async def remove_tag_from_asset(item_id: int, tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """アセットからタグを削除"""
    tag_service = AssetTagService(session=session)

    try:
        result = await tag_service.remove_tag(item_id, tag_id)
        return {
            "message": "Tag removed from asset successfully",
            "item": result["asset"],
        }
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
