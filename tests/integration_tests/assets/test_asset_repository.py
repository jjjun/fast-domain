from __future__ import annotations

import pytest
from repom import AsyncBaseRepository
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
)
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository
from tests.integration_tests.assets._tag_filter_support import seed_tagged_assets


@pytest.mark.parametrize(
    ("query", "expected_title"),
    [
        pytest.param("%", "Percent % Asset", id="percent-wildcard"),
        pytest.param("_", "Underscore_asset", id="underscore-wildcard"),
        pytest.param("needle", "Needle Asset", id="literal-query"),
    ],
)
async def test_asset_item_repository_escapes_like_wildcards(
    async_db_test,
    query,
    expected_title,
) -> None:
    await seed_tagged_assets(
        async_db_test,
        [
            {"title": "Percent % Asset", "identity_key": "q-percent"},
            {"title": "Underscore_asset", "identity_key": "q-underscore"},
            {"title": "Needle Asset", "identity_key": "q-needle"},
            {"title": "Other Asset", "identity_key": "q-other"},
        ],
    )

    records = await AssetItemRepository(session=async_db_test).find(
        params=AssetItemFilterParams(q=query),
        order_by="id:asc",
        limit=10,
    )

    assert [record.title for record in records] == [expected_title]


async def test_concurrent_duplicate_tag_create_returns_one_tag(monkeypatch, tmp_path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tag-create.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(AssetItemTagModel.__table__.create)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    original_lookup = AsyncBaseRepository._get_by_lookup_in_session
    competing_create = {"applied": False, "tag_id": None}

    async def lookup_with_concurrent_create(repository, session, lookup):
        existing = await original_lookup(repository, session, lookup)
        if existing is None and not competing_create["applied"]:
            competing_create["applied"] = True
            async with session_factory() as competing_session:
                tag = AssetItemTagModel(name=lookup["name"])
                competing_session.add(tag)
                await competing_session.commit()
                competing_create["tag_id"] = tag.id
        return existing

    monkeypatch.setattr(
        AsyncBaseRepository,
        "_get_by_lookup_in_session",
        lookup_with_concurrent_create,
    )

    try:
        async with session_factory() as session:
            tag = await AssetItemTagRepository(session=session).get_or_create(
                "Concurrent Tag"
            )

        assert competing_create["applied"] is True
        assert tag.id == competing_create["tag_id"]
        async with session_factory() as session:
            persisted_tags = await session.execute(
                select(AssetItemTagModel).where(
                    AssetItemTagModel.name == "concurrent tag"
                )
            )
            assert len(persisted_tags.scalars().all()) == 1
    finally:
        await engine.dispose()


async def test_asset_item_repository_filters_tags_with_or(async_db_test) -> None:
    await seed_tagged_assets(
        async_db_test,
        [
            {"title": "Sample Asset", "identity_key": "repo-sample", "tags": ["sample"]},
            {"title": "BGM Asset", "identity_key": "repo-bgm", "tags": ["bgm"]},
            {"title": "Other Asset", "identity_key": "repo-other", "tags": ["other"]},
            {"title": "Untagged Asset", "identity_key": "repo-untagged"},
        ],
    )

    repo = AssetItemRepository(session=async_db_test)
    records = await repo.find(
        params=AssetItemFilterParams(tags=["bgm", "sample"]),
        order_by="id:asc",
        options=AssetItemRepository.detail_load_options(),
        limit=10,
    )

    assert [record.title for record in records] == ["Sample Asset", "BGM Asset"]
    assert [[tag.name for tag in record.tags] for record in records] == [["sample"], ["bgm"]]


async def test_asset_item_repository_filters_tags_case_insensitively(async_db_test) -> None:
    await seed_tagged_assets(
        async_db_test,
        [
            {"title": "Mixed Tag Asset", "identity_key": "repo-mixed", "tags": ["Sample"]},
            {"title": "Other Asset", "identity_key": "repo-case-other", "tags": ["other"]},
        ],
    )

    repo = AssetItemRepository(session=async_db_test)
    records = await repo.find(
        params=AssetItemFilterParams(tags=["sample"]),
        order_by="id:asc",
        limit=10,
    )

    assert [record.title for record in records] == ["Mixed Tag Asset"]


async def test_asset_item_repository_combines_tags_with_type_and_source(async_db_test) -> None:
    await seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Admin YouTube Sample",
                "identity_key": "repo-admin-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Admin Link Sample",
                "identity_key": "repo-admin-link-sample",
                "asset_type": AssetType.LINK,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Mine YouTube Sample",
                "identity_key": "repo-mine-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "mine",
                "tags": ["sample"],
            },
        ],
    )

    repo = AssetItemRepository(session=async_db_test)
    records = await repo.find(
        params=AssetItemFilterParams(
            type=AssetType.YOUTUBE,
            source=["admin"],
            tags=["sample"],
        ),
        order_by="id:asc",
        limit=10,
    )

    assert [record.title for record in records] == ["Admin YouTube Sample"]
