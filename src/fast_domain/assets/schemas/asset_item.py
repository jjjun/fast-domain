from typing import TYPE_CHECKING, Optional, Dict, Any, Union, Literal, List, Annotated
from pydantic import BaseModel, field_validator, Field, Discriminator, Tag

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel


# =============================================================================
# Type-specific Update Schemas (型安全な更新スキーマ)
# =============================================================================

class AssetItemAudioUpdate(BaseModel):
    """Audio アセット更新スキーマ"""
    type: Literal["audio"] = Field(..., description="アセットタイプ（audio固定）")
    title: Optional[str] = Field(None, description="タイトル")
    duration_ms: Optional[int] = Field(None, description="再生時間（ミリ秒）")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemVideoUpdate(BaseModel):
    """Video アセット更新スキーマ"""
    type: Literal["video"] = Field(..., description="アセットタイプ（video固定）")
    title: Optional[str] = Field(None, description="タイトル")
    width: Optional[int] = Field(None, description="動画の幅（ピクセル）")
    height: Optional[int] = Field(None, description="動画の高さ（ピクセル）")
    fps: Optional[int] = Field(None, description="フレームレート")
    duration_ms: Optional[int] = Field(None, description="再生時間（ミリ秒）")
    codec: Optional[str] = Field(None, description="コーデック名")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemVoiceUpdate(BaseModel):
    """Voice アセット更新スキーマ"""
    type: Literal["voice"] = Field(..., description="アセットタイプ（voice固定）")
    title: Optional[str] = Field(None, description="タイトル")
    actor_name: Optional[str] = Field(None, description="声優名")
    character_name: Optional[str] = Field(None, description="キャラクター名")
    text: Optional[str] = Field(None, description="音声テキスト")
    duration_ms: Optional[int] = Field(None, description="再生時間（ミリ秒）")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemImageUpdate(BaseModel):
    """画像アセット更新スキーマ"""
    type: Literal["image"] = Field(..., description="アセットタイプ（image固定）")
    title: Optional[str] = Field(None, description="タイトル")
    width: Optional[int] = Field(None, description="画像の幅（ピクセル）")
    height: Optional[int] = Field(None, description="画像の高さ（ピクセル）")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemYoutubeUpdate(BaseModel):
    """YouTube アセット更新スキーマ"""
    type: Literal["youtube"] = Field(..., description="アセットタイプ（youtube固定）")
    title: Optional[str] = Field(None, description="タイトル")
    video_id: Optional[str] = Field(None, description="YouTube 動画ID")
    youtube_url: Optional[str] = Field(None, description="YouTube 動画URL")
    channel_name: Optional[str] = Field(None, description="チャンネル名")
    duration_ms: Optional[int] = Field(None, description="再生時間（ミリ秒）")
    thumbnail_url: Optional[str] = Field(None, description="サムネイルURL")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemImageCreate(BaseModel):
    """画像アセット作成スキーマ

    Note: ファイルアップロード時は Form データとして送信
    - file: UploadFile (multipart/form-data)
    - title: str
    - width: int (optional, 0の場合は自動検出)
    - height: int (optional, 0の場合は自動検出)
    - note: str (optional)
    - meta: JSON string (optional)
    """
    pass  # Form データで受け取るため、ここではスキーマ定義なし


class AssetItemYoutubeCreate(BaseModel):
    """YouTube アセット作成スキーマ"""
    title: Optional[str] = Field(None, description="タイトル（省略時はYouTube APIから自動取得）")
    youtube_url: str = Field(..., description="YouTube 動画URL")
    note: str = Field(default="", description="メモ")
    meta: Dict[str, Any] = Field(default_factory=dict, description="追加メタデータ")


class AssetItemLinkUpdate(BaseModel):
    """Link アセット更新スキーマ"""
    type: Literal["link"] = Field(..., description="アセットタイプ（link固定）")
    title: Optional[str] = Field(None, description="タイトル")
    url: Optional[str] = Field(None, description="URL")
    link_type: Optional[str] = Field(None, description="リンクタイプ（official_site, review等）")
    site_name: Optional[str] = Field(None, description="サイト名")
    description: Optional[str] = Field(None, description="説明")
    note: Optional[str] = Field(None, description="メモ")


class AssetItemLinkCreate(BaseModel):
    """Link アセット作成スキーマ"""
    title: Optional[str] = Field(None, description="タイトル（省略時はURLから自動取得）")
    url: str = Field(..., description="URL")
    link_type: str = Field(default="other", description="リンクタイプ（official_site, review等）")
    site_name: Optional[str] = Field(None, description="サイト名（省略時はURLから自動取得）")
    description: Optional[str] = Field(None, description="説明（省略時はURLから自動取得）")
    note: str = Field(default="", description="メモ")
    meta: Dict[str, Any] = Field(default_factory=dict, description="追加メタデータ")


# Discriminated Union for type-safe updates
AssetItemTypedUpdate = Union[
    AssetItemAudioUpdate,
    AssetItemVideoUpdate,
    AssetItemVoiceUpdate,
    AssetItemImageUpdate,
    AssetItemYoutubeUpdate,
    AssetItemLinkUpdate,
]


# =============================================================================
# AssetItemTag Schemas
# =============================================================================

class AssetItemTagCreate(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, v):
        if not v or not v.strip():
            raise ValueError("Tag name cannot be empty")
        return v.strip()


class AssetItemTagUpdate(BaseModel):
    name: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v):
        if v is not None and (not v or not v.strip()):
            raise ValueError("Tag name cannot be empty")
        return v.strip() if v else v


class AddTagsRequest(BaseModel):
    """アセットにタグを追加するリクエスト"""
    tag_names: list[str]

    @field_validator("tag_names")
    @classmethod
    def validate_tag_names(cls, v):
        if not v:
            raise ValueError("At least one tag name is required")
        # 空文字列を除外
        cleaned = [name.strip() for name in v if name and name.strip()]
        if not cleaned:
            raise ValueError("At least one valid tag name is required")
        return cleaned


# =============================================================================
# Response Schemas
# =============================================================================

# AssetItemTag Response（動的生成 with TYPE_CHECKING）
if TYPE_CHECKING:
    # 型チェック時: BaseModel として扱う（Pylance エラー回避）
    AssetItemTagResponse = BaseModel
else:
    # 実行時: 動的生成
    AssetItemTagResponse = AssetItemTagModel.get_response_schema()


# AssetItem Response（Union型 - type別に構造が変わる）
class AssetItemBaseResponse(BaseModel):
    """AssetItem の共通フィールド"""
    id: int
    title: str
    type: str
    identity_type: str
    identity_key: str
    note: str
    meta: Dict[str, Any]
    storage_path: str
    size_bytes: int
    created_at: str | None
    updated_at: str | None


class AssetItemAudioResponse(AssetItemBaseResponse):
    """Audio アセット Response"""
    type: Literal["audio"]
    duration_ms: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemVideoResponse(AssetItemBaseResponse):
    """Video アセット Response"""
    type: Literal["video"]
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration_ms: int | None = None
    codec: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemVoiceResponse(AssetItemBaseResponse):
    """Voice アセット Response"""
    type: Literal["voice"]
    actor_name: str | None = None
    character_name: str | None = None
    text: str | None = None
    duration_ms: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemImageResponse(AssetItemBaseResponse):
    """Image アセット Response"""
    type: Literal["image"]
    width: int | None = None
    height: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemYoutubeResponse(AssetItemBaseResponse):
    """YouTube アセット Response"""
    type: Literal["youtube"]
    video_id: str | None = None
    youtube_url: str | None = None
    channel_name: str | None = None
    duration_ms: int | None = None
    thumbnail_url: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemLinkResponse(AssetItemBaseResponse):
    """Link アセット Response"""
    type: Literal["link"]
    url: str | None = None
    link_type: str | None = None
    site_name: str | None = None
    description: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


# Discriminated Union（type フィールドで判別）
AssetItemResponse = Annotated[
    Union[
        AssetItemAudioResponse,
        AssetItemVideoResponse,
        AssetItemVoiceResponse,
        AssetItemImageResponse,
        AssetItemYoutubeResponse,
        AssetItemLinkResponse,
    ],
    Field(discriminator='type')
]


# =============================================================================
# Specialized Response Schemas
# =============================================================================

# AssetItem Responses
class AssetItemListResponse(BaseModel):
    """アセット一覧取得レスポンス"""
    items: List[AssetItemResponse]
    total: int | None = None


class AssetItemDetailResponse(BaseModel):
    """アセット詳細取得レスポンス"""
    item: AssetItemResponse


class AssetItemAudioCreateResponse(BaseModel):
    """Audio アセット作成レスポンス"""
    item: AssetItemAudioResponse


class AssetItemVideoCreateResponse(BaseModel):
    """Video アセット作成レスポンス"""
    item: AssetItemVideoResponse


class AssetItemImageCreateResponse(BaseModel):
    """画像アセット作成レスポンス"""
    item: AssetItemImageResponse


class AssetItemYoutubeCreateResponse(BaseModel):
    """YouTube アセット作成レスポンス"""
    item: AssetItemYoutubeResponse


class AssetItemLinkCreateResponse(BaseModel):
    """Link アセット作成レスポンス"""
    item: AssetItemLinkResponse


class AssetItemUpdateResponse(BaseModel):
    """アセット更新レスポンス"""
    item: AssetItemResponse


class AssetItemDeleteResponse(BaseModel):
    """アセット削除レスポンス"""
    message: str
    item: AssetItemResponse


# Tag Operation Responses
class AssetItemRestoreResponse(BaseModel):
    """Restore response for asset items."""
    message: str
    item: AssetItemResponse


class AddTagsResponse(BaseModel):
    """タグ追加レスポンス"""
    message: str
    added_tags: List["AssetItemTagResponse"]
    item: AssetItemResponse


class RemoveTagResponse(BaseModel):
    """タグ削除レスポンス"""
    message: str
    item: AssetItemResponse


# AssetItemTag Responses
class AssetItemTagListResponse(BaseModel):
    """タグ一覧取得レスポンス"""
    items: List["AssetItemTagResponse"]
    total: int | None = None


class AssetItemTagDetailResponse(BaseModel):
    """タグ詳細取得レスポンス"""
    item: "AssetItemTagResponse"


class AssetItemTagCreateResponse(BaseModel):
    """タグ作成レスポンス"""
    item: "AssetItemTagResponse"


class AssetItemTagUpdateResponse(BaseModel):
    """タグ更新レスポンス"""
    item: "AssetItemTagResponse"


class AssetItemTagDeleteResponse(BaseModel):
    """タグ削除レスポンス"""
    message: str
    item: "AssetItemTagResponse"
