from typing import TYPE_CHECKING, Optional, Dict, Any, Union, Literal, List, Annotated

from pydantic import BaseModel, field_validator, Field

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel


# =============================================================================
# Type-specific Update Schemas
# =============================================================================


class AssetItemAudioUpdate(BaseModel):
    """Audio asset update payload."""

    type: Literal["audio"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    duration_ms: Optional[int] = Field(None, description="Duration in milliseconds")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemVideoUpdate(BaseModel):
    """Video asset update payload."""

    type: Literal["video"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    width: Optional[int] = Field(None, description="Video width in pixels")
    height: Optional[int] = Field(None, description="Video height in pixels")
    fps: Optional[int] = Field(None, description="Frames per second")
    duration_ms: Optional[int] = Field(None, description="Duration in milliseconds")
    codec: Optional[str] = Field(None, description="Codec name")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemVoiceUpdate(BaseModel):
    """Voice asset update payload."""

    type: Literal["voice"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    actor_name: Optional[str] = Field(None, description="Actor or performer name")
    character_name: Optional[str] = Field(None, description="Character name")
    text: Optional[str] = Field(None, description="Transcript or spoken text")
    duration_ms: Optional[int] = Field(None, description="Duration in milliseconds")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemImageUpdate(BaseModel):
    """Image asset update payload."""

    type: Literal["image"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    width: Optional[int] = Field(None, description="Image width in pixels")
    height: Optional[int] = Field(None, description="Image height in pixels")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemYoutubeUpdate(BaseModel):
    """YouTube asset update payload."""

    type: Literal["youtube"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    video_id: Optional[str] = Field(None, description="YouTube video ID")
    youtube_url: Optional[str] = Field(None, description="YouTube URL")
    channel_name: Optional[str] = Field(None, description="Channel name")
    duration_ms: Optional[int] = Field(None, description="Duration in milliseconds")
    thumbnail_url: Optional[str] = Field(None, description="Thumbnail URL")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemImageCreate(BaseModel):
    """Placeholder schema for multipart image create requests.

    File-backed create endpoints use multipart form fields instead of a single
    JSON body schema.
    """

    pass  # Multipart requests are documented at the endpoint layer.


class AssetItemYoutubeCreate(BaseModel):
    """YouTube asset create payload."""

    title: Optional[str] = Field(None, description="Optional title override")
    youtube_url: str = Field(..., description="YouTube URL")
    note: str = Field(default="", description="Free-form note")
    meta: Dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata")


class AssetItemLinkUpdate(BaseModel):
    """Link asset update payload."""

    type: Literal["link"] = Field(..., description="Asset type")
    title: Optional[str] = Field(None, description="Asset title")
    url: Optional[str] = Field(None, description="URL")
    link_type: Optional[str] = Field(None, description="Link classification")
    site_name: Optional[str] = Field(None, description="Site name")
    description: Optional[str] = Field(None, description="Short description")
    note: Optional[str] = Field(None, description="Free-form note")


class AssetItemLinkCreate(BaseModel):
    """Link asset create payload."""

    title: Optional[str] = Field(None, description="Optional title override")
    url: str = Field(..., description="URL")
    link_type: str = Field(default="other", description="Link classification")
    site_name: Optional[str] = Field(None, description="Optional site name override")
    description: Optional[str] = Field(None, description="Optional description override")
    note: str = Field(default="", description="Free-form note")
    meta: Dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata")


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
    """Request payload for attaching tags to an asset."""

    tag_names: list[str]

    @field_validator("tag_names")
    @classmethod
    def validate_tag_names(cls, v):
        if not v:
            raise ValueError("At least one tag name is required")
        cleaned = [name.strip() for name in v if name and name.strip()]
        if not cleaned:
            raise ValueError("At least one valid tag name is required")
        return cleaned


# =============================================================================
# Response Schemas
# =============================================================================


if TYPE_CHECKING:
    AssetItemTagResponse = BaseModel
else:
    AssetItemTagResponse = AssetItemTagModel.get_response_schema()


class AssetItemBaseResponse(BaseModel):
    """Base response fields shared by all asset types."""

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
    deleted_at: str | None


class AssetItemAudioResponse(AssetItemBaseResponse):
    """Audio asset response."""

    type: Literal["audio"]
    duration_ms: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemVideoResponse(AssetItemBaseResponse):
    """Video asset response."""

    type: Literal["video"]
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration_ms: int | None = None
    codec: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemVoiceResponse(AssetItemBaseResponse):
    """Voice asset response."""

    type: Literal["voice"]
    actor_name: str | None = None
    character_name: str | None = None
    text: str | None = None
    duration_ms: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemImageResponse(AssetItemBaseResponse):
    """Image asset response."""

    type: Literal["image"]
    width: int | None = None
    height: int | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemYoutubeResponse(AssetItemBaseResponse):
    """YouTube asset response."""

    type: Literal["youtube"]
    video_id: str | None = None
    youtube_url: str | None = None
    channel_name: str | None = None
    duration_ms: int | None = None
    thumbnail_url: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemLinkResponse(AssetItemBaseResponse):
    """Link asset response."""

    type: Literal["link"]
    url: str | None = None
    link_type: str | None = None
    site_name: str | None = None
    description: str | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


AssetItemResponse = Annotated[
    Union[
        AssetItemAudioResponse,
        AssetItemVideoResponse,
        AssetItemVoiceResponse,
        AssetItemImageResponse,
        AssetItemYoutubeResponse,
        AssetItemLinkResponse,
    ],
    Field(discriminator="type"),
]


# =============================================================================
# Specialized Response Schemas
# =============================================================================


class AssetItemListResponse(BaseModel):
    """Asset list response."""

    items: List[AssetItemResponse]
    total: int | None = None


class AssetItemDetailResponse(BaseModel):
    """Asset detail response."""

    item: AssetItemResponse


class AssetItemAudioCreateResponse(BaseModel):
    """Audio asset create response."""

    item: AssetItemAudioResponse


class AssetItemVideoCreateResponse(BaseModel):
    """Video asset create response."""

    item: AssetItemVideoResponse


class AssetItemImageCreateResponse(BaseModel):
    """Image asset create response."""

    item: AssetItemImageResponse


class AssetItemYoutubeCreateResponse(BaseModel):
    """YouTube asset create response."""

    item: AssetItemYoutubeResponse


class AssetItemLinkCreateResponse(BaseModel):
    """Link asset create response."""

    item: AssetItemLinkResponse


class AssetItemUpdateResponse(BaseModel):
    """Asset update response."""

    item: AssetItemResponse


class AssetItemDeleteResponse(BaseModel):
    """Asset delete response."""

    message: str
    item: AssetItemResponse


class AssetItemRestoreResponse(BaseModel):
    """Asset restore response."""

    message: str
    item: AssetItemResponse


class AddTagsResponse(BaseModel):
    """Add-tags response."""

    message: str
    added_tags: List["AssetItemTagResponse"]
    item: AssetItemResponse


class RemoveTagResponse(BaseModel):
    """Remove-tag response."""

    message: str
    item: AssetItemResponse


class AssetItemTagListResponse(BaseModel):
    """Tag list response."""

    items: List["AssetItemTagResponse"]
    total: int | None = None


class AssetItemTagDetailResponse(BaseModel):
    """Tag detail response."""

    item: "AssetItemTagResponse"


class AssetItemTagCreateResponse(BaseModel):
    """Tag create response."""

    item: "AssetItemTagResponse"


class AssetItemTagUpdateResponse(BaseModel):
    """Tag update response."""

    item: "AssetItemTagResponse"


class AssetItemTagDeleteResponse(BaseModel):
    """Tag delete response."""

    message: str
    item: "AssetItemTagResponse"
