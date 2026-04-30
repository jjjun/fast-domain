from typing import TYPE_CHECKING, Optional, Dict, Any, Union, Literal, List, Annotated

from pydantic import BaseModel, ConfigDict, field_validator, Field

from fast_domain.assets.models.asset_item import AssetVisibility
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_youtube import (
    ThumbnailSyncStatus,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.models.asset_item_link import SiteCheckStatus, ScreenshotSyncStatus


# =============================================================================
# Common Update Schema
# =============================================================================


class AssetItemUpdate(BaseModel):
    """Common update payload limited to user-editable asset fields."""

    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(None, description="Asset title")
    note: Optional[str] = Field(None, description="Free-form note")
    visibility: Optional[AssetVisibility] = Field(None, description="Media visibility")

    @field_validator("title")
    @classmethod
    def validate_title(cls, v):
        if v is not None and not v.strip():
            raise ValueError("title cannot be empty")
        return v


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
    visibility: AssetVisibility = Field(
        default=AssetVisibility.AUTHENTICATED,
        description="Media visibility",
    )
    download_requested: bool = Field(
        default=False,
        description="Whether to include this YouTube asset in download tasks",
    )
    download_mode: YoutubeDownloadMode = Field(
        default=YoutubeDownloadMode.NORMAL,
        description="Preferred download mode",
    )


class AssetItemYoutubeDownloadUpdate(BaseModel):
    """YouTube download setting update payload."""

    model_config = ConfigDict(extra="forbid")

    download_requested: bool | None = Field(
        default=None,
        description="Whether to include this YouTube asset in download tasks",
    )
    download_mode: YoutubeDownloadMode | None = Field(
        default=None,
        description="Preferred download mode",
    )


class AssetItemYoutubeDownloadRequest(BaseModel):
    """Request payload for enqueueing a YouTube asset download."""

    model_config = ConfigDict(extra="forbid")

    download_mode: YoutubeDownloadMode | None = Field(
        default=None,
        description="Preferred download mode for this request",
    )


class AssetItemLinkCreate(BaseModel):
    """Link asset create payload."""

    title: Optional[str] = Field(None, description="Optional title override")
    url: str = Field(..., description="URL")
    link_type: str = Field(default="other", description="Link classification")
    site_name: Optional[str] = Field(None, description="Optional site name override")
    description: Optional[str] = Field(None, description="Optional description override")
    note: str = Field(default="", description="Free-form note")
    meta: Dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata")
    visibility: AssetVisibility = Field(
        default=AssetVisibility.AUTHENTICATED,
        description="Media visibility",
    )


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
    content_url: str | None
    size_bytes: int
    created_at: str | None
    updated_at: str | None
    deleted_at: str | None
    verification_status: str
    verified_at: str | None
    verification_error: str
    visibility: str
    source: str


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
    thumbnail_content_url: str | None = None
    thumbnail_sync_status: ThumbnailSyncStatus | None = None
    download_requested: bool = False
    download_mode: YoutubeDownloadMode | None = None
    download_status: YoutubeDownloadStatus | None = None
    download_task_log_id: int | None = None
    download_arq_job_id: str | None = None
    download_content_url: str | None = None
    download_audio_content_url: str | None = None
    download_video_content_url: str | None = None
    downloaded_at: str | None = None
    download_requested_at: str | None = None
    download_started_at: str | None = None
    download_finished_at: str | None = None
    download_error: str = ""
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


class AssetItemLinkResponse(AssetItemBaseResponse):
    """Link asset response."""

    type: Literal["link"]
    url: str | None = None
    link_type: str | None = None
    site_name: str | None = None
    description: str | None = None
    site_check_status: SiteCheckStatus | None = None
    site_checked_at: str | None = None
    site_check_http_status: int | None = None
    screenshot_content_url: str | None = None
    screenshot_sync_status: ScreenshotSyncStatus | None = None
    type_id: int | None = None
    tags: List["AssetItemTagResponse"] | None = None


AssetItemResponse = Annotated[
    Union[
        AssetItemAudioResponse,
        AssetItemVideoResponse,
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


class AssetSourceResponse(BaseModel):
    """One source option available for asset filtering."""

    value: str
    count: int


class AssetSourceListResponse(BaseModel):
    """Available asset source options."""

    items: List[AssetSourceResponse]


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


class AssetItemYoutubeDownloadUpdateResponse(BaseModel):
    """YouTube download setting update response."""

    item: AssetItemYoutubeResponse


class AssetItemYoutubeDownloadRequestResponse(BaseModel):
    """YouTube download request enqueue response."""

    item: AssetItemYoutubeResponse
    task_log_id: int
    arq_job_id: str | None = None
    status: str


class AssetItemYoutubeDownloadDeleteResponse(BaseModel):
    """YouTube downloaded media delete response."""

    item: AssetItemYoutubeResponse
    file_deleted: bool
    status: str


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
