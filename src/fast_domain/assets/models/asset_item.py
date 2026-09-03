from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from repom.mixins.soft_delete import SoftDeletableMixin
from repom.utility import get_plural_tablename
from sqlalchemy import JSON, CheckConstraint, DateTime, Integer, String, Text
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.repom import BaseModelAuto

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
    from fast_domain.assets.models.asset_item_image import AssetItemImageModel
    from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
    from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
    from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
    from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
    from fast_domain.assets.models.asset_item_verification_log import (
        AssetItemVerificationLogModel,
    )
    from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
    from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel


def _enum_values(cls) -> list[str]:
    return [e.value for e in cls]


class AssetType(str, Enum):
    """Enumeration of supported generic asset types."""

    AUDIO = "audio"
    VIDEO = "video"
    IMAGE = "image"
    YOUTUBE = "youtube"
    LINK = "link"


class AssetVerificationStatus(str, Enum):
    """Verification lifecycle for file-backed asset metadata."""

    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    VERIFICATION_FAILED = "verification_failed"


class AssetVisibility(str, Enum):
    """Delivery visibility for asset media."""

    PUBLIC = "public"
    AUTHENTICATED = "authenticated"
    ADMIN = "admin"


class AssetLicenseStatus(str, Enum):
    """Generic rights review status for an asset's license metadata."""

    UNKNOWN = "unknown"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    RESTRICTED = "restricted"
    REJECTED = "rejected"


class AssetItemModel(BaseModelAuto, SoftDeletableMixin, use_created_at=True, use_updated_at=True):
    """Core model representing a generic asset item."""

    __tablename__ = get_plural_tablename(__file__)

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"description": "Asset title"},
    )
    type: Mapped[AssetType] = mapped_column(
        SQLEnum(AssetType, values_callable=_enum_values),
        nullable=False,
        info={"description": "Asset type"},
    )
    identity_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="",
        info={"description": "Canonical identity type"},
    )
    identity_key: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="",
        info={"description": "Canonical identity key"},
    )
    meta: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="Arbitrary asset metadata stored as JSON.",
        info={"description": "Arbitrary asset metadata"},
    )
    storage_path: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        info={"description": "Stored file path"},
    )
    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={"description": "Stored file size in bytes"},
    )
    note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Free-form note"},
    )
    verification_status: Mapped[AssetVerificationStatus] = mapped_column(
        SQLEnum(AssetVerificationStatus, values_callable=_enum_values),
        nullable=False,
        default=AssetVerificationStatus.NOT_REQUIRED,
        info={"description": "Verification status for file metadata"},
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={"description": "Timestamp of latest successful verification attempt"},
    )
    verification_attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={"description": "Timestamp of latest verification attempt"},
    )
    verification_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info={"description": "Number of consecutive failed verification retry attempts"},
    )
    verification_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={"description": "Timestamp when automatic failed verification retry was disabled"},
    )
    verification_disabled_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Reason automatic failed verification retry was disabled"},
    )
    verification_error: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Latest verification error message"},
    )
    visibility: Mapped[AssetVisibility] = mapped_column(
        SQLEnum(AssetVisibility, values_callable=_enum_values),
        nullable=False,
        default=AssetVisibility.AUTHENTICATED,
        info={"description": "Visibility policy for media delivery"},
    )
    source: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="legacy",
        info={"description": "Registration origin (e.g. domain name or process name)"},
    )
    license_status: Mapped[AssetLicenseStatus] = mapped_column(
        SQLEnum(AssetLicenseStatus, values_callable=_enum_values),
        nullable=False,
        default=AssetLicenseStatus.UNKNOWN,
        index=True,
        info={"description": "Rights review status for the asset's license metadata"},
    )
    license_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="",
        info={"description": "URL documenting the asset's license or usage terms"},
    )
    license_note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Free-form note about the asset's license"},
    )
    attribution: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        info={"description": "Required attribution text for the asset"},
    )

    audio: Mapped[Optional["AssetItemAudioModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="noload",
        uselist=False,
    )
    image: Mapped[Optional["AssetItemImageModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="noload",
        uselist=False,
    )
    video: Mapped[Optional["AssetItemVideoModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="noload",
        uselist=False,
    )
    youtube: Mapped[Optional["AssetItemYoutubeModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="noload",
        uselist=False,
    )
    link: Mapped[Optional["AssetItemLinkModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        lazy="noload",
        uselist=False,
    )
    tag_links: Mapped[List["AssetItemTagLinkModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="noload",
    )
    tags: Mapped[List["AssetItemTagModel"]] = relationship(
        secondary="asset_item_tag_links",
        back_populates="items",
        lazy="noload",
        overlaps="tag_links",
    )
    verification_logs: Mapped[List["AssetItemVerificationLogModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="noload",
    )
    job_logs: Mapped[List["AssetItemJobLogModel"]] = relationship(
        back_populates="asset_item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="noload",
    )

    __table_args__ = (
        CheckConstraint("title != ''", name="ck_asset_items_title_not_empty"),
        CheckConstraint("identity_type != ''", name="ck_asset_items_identity_type_not_empty"),
        CheckConstraint("identity_key != ''", name="ck_asset_items_identity_key_not_empty"),
    )
