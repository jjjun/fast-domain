"""init

Revision ID: da567bc9c62c
Revises: 
Create Date: 2026-02-04 20:55:10.712529

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'da567bc9c62c'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

assettype_enum = sa.Enum("audio", "video", "image", "youtube", "link", name="assettype")


def upgrade() -> None:
    # Drop legacy tables from a previous schema (may not exist on a fresh DB)
    op.execute("DROP TABLE IF EXISTS users")
    op.execute("DROP TABLE IF EXISTS products")

    # Create assettype enum idempotently via DO block
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE assettype AS ENUM ('audio', 'video', 'image', 'youtube', 'link');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)

    # auth_users — base: display_name/avatar_url added by b1d5e7a9c3f4
    op.create_table(
        "auth_users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("hashed_password", sa.String(length=1024), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("is_superuser", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("role", sa.String(length=50), nullable=False, server_default="user"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_auth_users_email"), "auth_users", ["email"], unique=True)

    # asset_items — use raw SQL for type column to avoid SQLAlchemy enum event system
    # verification/visibility/source columns added by later migrations
    op.execute("""
        CREATE TABLE asset_items (
            id SERIAL PRIMARY KEY,
            title VARCHAR(255) NOT NULL,
            type assettype NOT NULL,
            identity_type VARCHAR(64) NOT NULL DEFAULT '',
            identity_key VARCHAR(512) NOT NULL DEFAULT '',
            meta JSON NOT NULL DEFAULT '{}',
            storage_path VARCHAR(512) NOT NULL DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ,
            deleted_at TIMESTAMPTZ,
            CONSTRAINT ck_asset_items_title_not_empty CHECK (title != ''),
            CONSTRAINT ck_asset_items_identity_type_not_empty CHECK (identity_type != ''),
            CONSTRAINT ck_asset_items_identity_key_not_empty CHECK (identity_key != '')
        )
    """)

    # asset_item_tags
    op.create_table(
        "asset_item_tags",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.CheckConstraint("name != ''", name="ck_asset_item_tags_name_not_empty"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    # asset_item_tag_links
    op.create_table(
        "asset_item_tag_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("asset_item_tag_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["asset_item_tag_id"], ["asset_item_tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_item_id", "asset_item_tag_id", name="uq_asset_item_tag_links"),
    )
    op.create_index("ix_asset_item_tag_links_asset_item_id", "asset_item_tag_links", ["asset_item_id"])
    op.create_index("ix_asset_item_tag_links_asset_item_tag_id", "asset_item_tag_links", ["asset_item_tag_id"])

    # asset_item_images (note column dropped later by BC-2 migration e1a3c5d7f9b2)
    op.create_table(
        "asset_item_images",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_asset_item_images_asset_item_id", "asset_item_images", ["asset_item_id"])

    # asset_item_audios
    op.create_table(
        "asset_item_audios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_asset_item_audios_asset_item_id", "asset_item_audios", ["asset_item_id"])

    # asset_item_videos
    op.create_table(
        "asset_item_videos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("codec", sa.String(50), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_asset_item_videos_asset_item_id", "asset_item_videos", ["asset_item_id"])

    # asset_item_youtubes — thumbnail storage/status columns added by c7e2a4f8d1b3 and e1a3c5d7f9b2
    op.create_table(
        "asset_item_youtubes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("video_id", sa.String(20), nullable=False),
        sa.Column("youtube_url", sa.String(255), nullable=False),
        sa.Column("channel_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("thumbnail_url", sa.String(512), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_item_id"),
    )
    op.create_index("ix_asset_item_youtubes_asset_item_id", "asset_item_youtubes", ["asset_item_id"])

    # asset_item_links
    op.create_table(
        "asset_item_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("link_type", sa.String(50), nullable=False, server_default="other"),
        sa.Column("site_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_item_id"),
    )
    op.create_index("ix_asset_item_links_asset_item_id", "asset_item_links", ["asset_item_id"])


def downgrade() -> None:
    op.drop_index("ix_asset_item_links_asset_item_id", table_name="asset_item_links")
    op.drop_table("asset_item_links")
    op.drop_index("ix_asset_item_youtubes_asset_item_id", table_name="asset_item_youtubes")
    op.drop_table("asset_item_youtubes")
    op.drop_index("ix_asset_item_videos_asset_item_id", table_name="asset_item_videos")
    op.drop_table("asset_item_videos")
    op.drop_index("ix_asset_item_audios_asset_item_id", table_name="asset_item_audios")
    op.drop_table("asset_item_audios")
    op.drop_index("ix_asset_item_images_asset_item_id", table_name="asset_item_images")
    op.drop_table("asset_item_images")
    op.drop_index("ix_asset_item_tag_links_asset_item_tag_id", table_name="asset_item_tag_links")
    op.drop_index("ix_asset_item_tag_links_asset_item_id", table_name="asset_item_tag_links")
    op.drop_table("asset_item_tag_links")
    op.drop_table("asset_item_tags")
    op.drop_table("asset_items")
    assettype_enum.drop(op.get_bind(), checkfirst=True)
    op.drop_index(op.f("ix_auth_users_email"), table_name="auth_users")
    op.drop_table("auth_users")

