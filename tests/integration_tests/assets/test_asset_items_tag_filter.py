from __future__ import annotations

from datetime import datetime, timezone
from time import perf_counter

import pytest
from repom import AsyncBaseRepository
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
)
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository


def _asset(
    *,
    title: str,
    identity_key: str,
    asset_type: AssetType = AssetType.LINK,
    source: str = "admin",
    note: str = "",
    license_status: AssetLicenseStatus | None = None,
    visibility: AssetVisibility | None = None,
) -> AssetItemModel:
    return AssetItemModel(
        title=title,
        type=asset_type,
        identity_type="tag-filter-test",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note=note,
        source=source,
        license_status=license_status or AssetLicenseStatus.UNKNOWN,
        visibility=visibility or AssetVisibility.AUTHENTICATED,
    )


async def _seed_tagged_assets(async_db_test, asset_specs):
    tags_by_name: dict[str, AssetItemTagModel] = {}
    assets: list[AssetItemModel] = []

    for spec in asset_specs:
        asset = _asset(
            title=spec["title"],
            identity_key=spec["identity_key"],
            asset_type=spec.get("asset_type", AssetType.LINK),
            source=spec.get("source", "admin"),
            note=spec.get("note", ""),
            license_status=spec.get("license_status"),
            visibility=spec.get("visibility"),
        )
        assets.append(asset)
        for tag_name in spec.get("tags", []):
            tags_by_name.setdefault(tag_name, AssetItemTagModel(name=tag_name))

    async_db_test.add_all([*assets, *tags_by_name.values()])
    await async_db_test.flush()

    for asset, spec in zip(assets, asset_specs):
        for tag_name in spec.get("tags", []):
            async_db_test.add(
                AssetItemTagLinkModel(
                    asset_item_id=asset.id,
                    asset_item_tag_id=tags_by_name[tag_name].id,
                )
            )

    await async_db_test.commit()
    return assets


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected_title"),
    [
        ("%", "Percent % Asset"),
        ("_", "Underscore_asset"),
        ("needle", "Needle Asset"),
    ],
)
async def test_asset_item_repository_escapes_like_wildcards(
    async_db_test,
    query,
    expected_title,
) -> None:
    await _seed_tagged_assets(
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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
async def test_asset_item_repository_filters_tags_with_or(async_db_test) -> None:
    await _seed_tagged_assets(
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


@pytest.mark.asyncio
async def test_asset_item_repository_filters_tags_case_insensitively(async_db_test) -> None:
    await _seed_tagged_assets(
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


@pytest.mark.asyncio
async def test_asset_item_repository_combines_tags_with_type_and_source(async_db_test) -> None:
    await _seed_tagged_assets(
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


@pytest.mark.asyncio
async def test_assets_items_tags_query_filters_before_pagination(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "Earlier Unmatched", "identity_key": "api-unmatched", "tags": ["other"]},
            {"title": "First Sample", "identity_key": "api-sample-1", "tags": ["sample"]},
            {"title": "Second Sample", "identity_key": "api-sample-2", "tags": ["sample"]},
        ],
    )

    response = assets_api_client.get("/assets/items?tags=sample&order_by=id:asc&limit=1")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [assets[1].id]


@pytest.mark.asyncio
async def test_assets_items_tags_query_total_is_deduped_before_pagination(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Multi Tag",
                "identity_key": "api-total-multi",
                "tags": ["sample", "bgm"],
            },
            {"title": "Sample Only", "identity_key": "api-total-sample", "tags": ["sample"]},
            {"title": "Other", "identity_key": "api-total-other", "tags": ["other"]},
        ],
    )

    response = assets_api_client.get(
        "/assets/items?tags=sample&tags=bgm&order_by=id:asc&limit=1"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [assets[0].id]


def test_assets_items_rejects_long_q_filter(assets_api_client) -> None:
    response = assets_api_client.get("/assets/items", params={"q": "x" * 257})

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_assets_items_tags_query_combines_with_type_and_source(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Admin YouTube Sample",
                "identity_key": "api-admin-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Admin YouTube BGM",
                "identity_key": "api-admin-youtube-bgm",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["bgm"],
            },
            {
                "title": "Admin Link Sample",
                "identity_key": "api-admin-link-sample",
                "asset_type": AssetType.LINK,
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Mine YouTube Sample",
                "identity_key": "api-mine-youtube-sample",
                "asset_type": AssetType.YOUTUBE,
                "source": "mine",
                "tags": ["sample"],
            },
            {
                "title": "Admin YouTube Other",
                "identity_key": "api-admin-youtube-other",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "tags": ["other"],
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items"
        "?type=youtube"
        "&source=admin"
        "&tags=bgm"
        "&tags=sample"
        "&order_by=id:asc"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [assets[0].id, assets[1].id]


@pytest.mark.asyncio
async def test_assets_items_exclude_source_filters_and_updates_total(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Curated Sample",
                "identity_key": "api-exclude-curated",
                "source": "admin",
                "tags": ["sample"],
            },
            {
                "title": "Editor Sample",
                "identity_key": "api-exclude-editor",
                "source": "markdown_editor",
                "tags": ["sample"],
            },
            {
                "title": "Editor Other",
                "identity_key": "api-exclude-editor-other",
                "source": "markdown_editor",
                "tags": ["other"],
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items"
        "?q=Sample"
        "&type=link"
        "&tags=sample"
        "&exclude_source=markdown_editor"
        "&order_by=id:asc"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [assets[0].id]


@pytest.mark.asyncio
async def test_assets_items_exclude_source_repeats_and_source_intersects(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "Admin", "identity_key": "api-exclude-admin", "source": "admin"},
            {
                "title": "Editor",
                "identity_key": "api-exclude-editor-repeat",
                "source": "markdown_editor",
            },
            {"title": "Legacy", "identity_key": "api-exclude-legacy", "source": "legacy"},
        ],
    )

    unfiltered_response = assets_api_client.get("/assets/items?order_by=id:asc")
    excluded_response = assets_api_client.get(
        "/assets/items"
        "?exclude_source=markdown_editor"
        "&exclude_source=legacy"
        "&order_by=id:asc"
    )
    source_response = assets_api_client.get(
        "/assets/items?source=admin&exclude_source=admin&order_by=id:asc"
    )

    assert unfiltered_response.status_code == 200
    assert unfiltered_response.json()["total"] == 3
    assert [item["id"] for item in unfiltered_response.json()["items"]] == [
        asset.id for asset in assets
    ]

    assert excluded_response.status_code == 200
    assert excluded_response.json()["total"] == 1
    assert [item["id"] for item in excluded_response.json()["items"]] == [assets[0].id]

    assert source_response.status_code == 200
    assert source_response.json()["total"] == 0
    assert source_response.json()["items"] == []


@pytest.mark.asyncio
async def test_assets_items_source_query_repeats_with_or_semantics(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "Admin", "identity_key": "api-source-or-admin", "source": "admin"},
            {
                "title": "Editor",
                "identity_key": "api-source-or-editor",
                "source": "markdown_editor",
            },
            {"title": "Legacy", "identity_key": "api-source-or-legacy", "source": "legacy"},
        ],
    )

    response = assets_api_client.get(
        "/assets/items?source=admin&source=markdown_editor&order_by=id:asc"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [assets[0].id, assets[1].id]


@pytest.mark.asyncio
async def test_assets_items_license_status_query_narrows_results(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Approved Asset",
                "identity_key": "api-license-approved",
                "license_status": AssetLicenseStatus.APPROVED,
            },
            {
                "title": "Needs Review Asset",
                "identity_key": "api-license-needs-review",
                "license_status": AssetLicenseStatus.NEEDS_REVIEW,
            },
            {
                "title": "Unknown Asset",
                "identity_key": "api-license-unknown",
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items?license_status=approved&order_by=id:asc"
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [assets[0].id]
    assert body["items"][0]["license_status"] == "approved"


@pytest.mark.asyncio
async def test_assets_items_visibility_query_narrows_results(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Public Asset",
                "identity_key": "api-visibility-public",
                "visibility": AssetVisibility.PUBLIC,
            },
            {
                "title": "Admin Asset",
                "identity_key": "api-visibility-admin",
                "visibility": AssetVisibility.ADMIN,
            },
            {
                "title": "Authenticated Asset",
                "identity_key": "api-visibility-authenticated",
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items?visibility=public&order_by=id:asc"
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [assets[0].id]
    assert body["items"][0]["visibility"] == "public"


@pytest.mark.asyncio
async def test_assets_items_visibility_query_combines_with_type_and_source(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Admin YouTube Public",
                "identity_key": "api-visibility-admin-youtube-public",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "visibility": AssetVisibility.PUBLIC,
            },
            {
                "title": "Admin YouTube Admin-Only",
                "identity_key": "api-visibility-admin-youtube-admin",
                "asset_type": AssetType.YOUTUBE,
                "source": "admin",
                "visibility": AssetVisibility.ADMIN,
            },
            {
                "title": "Mine YouTube Public",
                "identity_key": "api-visibility-mine-youtube-public",
                "asset_type": AssetType.YOUTUBE,
                "source": "mine",
                "visibility": AssetVisibility.PUBLIC,
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items"
        "?type=youtube"
        "&source=admin"
        "&visibility=public"
        "&order_by=id:asc"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [assets[0].id]


@pytest.mark.asyncio
async def test_assets_items_ids_query_returns_matching_items(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {"title": "First", "identity_key": "api-ids-first"},
            {"title": "Second", "identity_key": "api-ids-second"},
            {"title": "Third", "identity_key": "api-ids-third"},
            {"title": "Fourth", "identity_key": "api-ids-fourth"},
        ],
    )
    wanted = [assets[0].id, assets[1].id, assets[2].id]

    response = assets_api_client.get(
        "/assets/items",
        params=[("ids", asset_id) for asset_id in wanted] + [("order_by", "id:asc")],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert [item["id"] for item in body["items"]] == wanted


@pytest.mark.asyncio
async def test_assets_items_ids_query_combines_with_type_filter(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "YouTube Asset",
                "identity_key": "api-ids-youtube",
                "asset_type": AssetType.YOUTUBE,
            },
            {
                "title": "Link Asset",
                "identity_key": "api-ids-link",
                "asset_type": AssetType.LINK,
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items",
        params=[
            ("ids", assets[0].id),
            ("ids", assets[1].id),
            ("type", "youtube"),
            ("order_by", "id:asc"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [assets[0].id]


@pytest.mark.asyncio
async def test_assets_items_ids_query_ignores_missing_id(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [{"title": "Only Asset", "identity_key": "api-ids-missing"}],
    )
    missing_id = assets[0].id + 1_000_000

    response = assets_api_client.get(
        "/assets/items",
        params=[("ids", assets[0].id), ("ids", missing_id), ("order_by", "id:asc")],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [assets[0].id]


async def test_assets_items_ids_query_rejects_more_than_100_values(
    assets_api_client,
) -> None:
    response = assets_api_client.get(
        "/assets/items", params=[("ids", index + 1) for index in range(101)]
    )

    assert response.status_code == 422
    assert "100" in response.text


@pytest.mark.asyncio
async def test_assets_items_ids_query_deduplicates_before_counting(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [{"title": "Repeated Asset", "identity_key": "api-ids-duplicate"}],
    )

    response = assets_api_client.get(
        "/assets/items", params=[("ids", assets[0].id)] * 150
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [assets[0].id]


def test_assets_items_openapi_exposes_repeatable_ids_filter(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    parameters = response.json()["paths"]["/assets/items"]["get"]["parameters"]
    ids_param = next(param for param in parameters if param["name"] == "ids")

    assert "at most 100" in ids_param["description"].lower()
    assert ids_param["schema"]["anyOf"][0]["type"] == "array"
    assert ids_param["schema"]["anyOf"][0]["items"]["type"] == "integer"


def test_assets_items_openapi_exposes_visibility_filter(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    parameters = response.json()["paths"]["/assets/items"]["get"]["parameters"]
    assert any(param["name"] == "visibility" for param in parameters)


def test_assets_items_openapi_exposes_license_metadata(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    data = response.json()

    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    assert any(param["name"] == "license_status" for param in parameters)

    schemas = data["components"]["schemas"]
    link_response_props = schemas["AssetItemLinkResponse"]["properties"]
    update_props = schemas["AssetItemUpdate"]["properties"]
    for field in ("license_status", "license_url", "license_note", "attribution"):
        assert field in link_response_props
        assert field in update_props


def test_assets_items_openapi_exposes_repeatable_exclude_source_filter(
    assets_api_client,
) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    parameters = response.json()["paths"]["/assets/items"]["get"]["parameters"]
    exclude_source_param = next(
        param for param in parameters if param["name"] == "exclude_source"
    )

    assert "Repeat to exclude multiple origins" in exclude_source_param["description"]
    assert exclude_source_param["schema"]["anyOf"][0]["type"] == "array"
    assert exclude_source_param["schema"]["anyOf"][0]["items"]["type"] == "string"


def test_assets_items_openapi_exposes_repeatable_source_filter(
    assets_api_client,
) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    parameters = response.json()["paths"]["/assets/items"]["get"]["parameters"]
    source_param = next(param for param in parameters if param["name"] == "source")

    assert "OR semantics" in source_param["description"]
    assert source_param["schema"]["anyOf"][0]["type"] == "array"
    assert source_param["schema"]["anyOf"][0]["items"]["type"] == "string"


@pytest.mark.asyncio
async def test_assets_items_blank_source_query_preserves_unfiltered_behavior(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Blank Source Admin",
                "identity_key": "api-blank-source-admin",
                "source": "admin",
            },
            {
                "title": "Blank Source Editor",
                "identity_key": "api-blank-source-editor",
                "source": "markdown_editor",
            },
        ],
    )

    unfiltered_response = assets_api_client.get("/assets/items?order_by=id:asc")
    blank_response = assets_api_client.get(
        "/assets/items?source=&source=%20&order_by=id:asc"
    )

    assert unfiltered_response.status_code == 200
    assert blank_response.status_code == 200
    assert blank_response.json()["total"] == unfiltered_response.json()["total"]
    assert [item["id"] for item in blank_response.json()["items"]] == [
        item["id"] for item in unfiltered_response.json()["items"]
    ]
    assert [asset.id for asset in assets] == [
        item["id"] for item in unfiltered_response.json()["items"]
    ]


@pytest.mark.asyncio
async def test_assets_items_blank_source_mixed_with_value_drops_blank(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Mixed Source Admin",
                "identity_key": "api-mixed-source-admin",
                "source": "admin",
            },
            {
                "title": "Mixed Source Editor",
                "identity_key": "api-mixed-source-editor",
                "source": "markdown_editor",
            },
        ],
    )

    response = assets_api_client.get(
        "/assets/items?source=&source=admin&order_by=id:asc"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [assets[0].id]


@pytest.mark.asyncio
async def test_assets_items_blank_tags_query_preserves_unfiltered_behavior(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Blank Filter Sample",
                "identity_key": "api-blank-sample",
                "tags": ["sample"],
            },
            {"title": "Blank Filter Other", "identity_key": "api-blank-other", "tags": ["other"]},
        ],
    )

    response = assets_api_client.get("/assets/items?tags=&tags=%20&order_by=id:asc")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [asset.id for asset in assets]
    assert all(item["tags"] for item in response.json()["items"])


@pytest.mark.asyncio
async def test_assets_items_response_includes_empty_tags_for_untagged_asset(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [{"title": "Untagged API", "identity_key": "api-untagged-response"}],
    )

    response = assets_api_client.get("/assets/items?order_by=id:asc")

    assert response.status_code == 200
    item = next(item for item in response.json()["items"] if item["id"] == assets[0].id)
    assert item["tags"] == []


@pytest.mark.asyncio
async def test_assets_tags_bulk_remove_supports_partial_success(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": "Bulk Target",
                "identity_key": "api-bulk-target",
                "tags": ["sample", "bgm"],
            },
            {
                "title": "Bulk Other",
                "identity_key": "api-bulk-other",
                "tags": ["other"],
            },
        ],
    )
    tags = (
        (await async_db_test.execute(select(AssetItemTagModel)))
        .scalars()
        .all()
    )
    tag_ids = {tag.name: tag.id for tag in tags}

    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={
            "pairs": [
                {
                    "asset_item_id": assets[0].id,
                    "tag_ids": [
                        tag_ids["sample"],
                        tag_ids["sample"],
                        tag_ids["other"],
                    ],
                },
                {"asset_item_id": 999999, "tag_ids": [tag_ids["bgm"]]},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["updated_items"]] == [assets[0].id]
    assert body["updated_items"][0]["tags"] == [{"id": tag_ids["bgm"], "name": "bgm"}]
    assert body["failed_pairs"] == [
        {
            "asset_item_id": assets[0].id,
            "tag_ids": [tag_ids["other"]],
            "reason": "tag_not_associated",
        },
        {
            "asset_item_id": 999999,
            "tag_ids": [tag_ids["bgm"]],
            "reason": "asset_not_found",
        },
    ]


@pytest.mark.asyncio
async def test_assets_tags_bulk_remove_reports_soft_deleted_asset_not_found(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await _seed_tagged_assets(
        async_db_test,
        [{"title": "Deleted Bulk Target", "identity_key": "api-bulk-deleted", "tags": ["sample"]}],
    )
    asset = assets[0]
    asset.deleted_at = datetime.now(timezone.utc)
    await async_db_test.commit()
    tag = (
        await async_db_test.execute(
            select(AssetItemTagModel).where(AssetItemTagModel.name == "sample")
        )
    ).scalar_one()

    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={"pairs": [{"asset_item_id": asset.id, "tag_ids": [tag.id]}]},
    )

    assert response.status_code == 200
    assert response.json()["updated_items"] == []
    assert response.json()["failed_pairs"] == [
        {
            "asset_item_id": asset.id,
            "tag_ids": [tag.id],
            "reason": "asset_not_found",
        }
    ]


def test_assets_items_openapi_exposes_tags_filter(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    data = response.json()

    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    tags_param = next(param for param in parameters if param["name"] == "tags")

    assert "Multiple values use OR semantics" in tags_param["description"]
    assert "case-insensitive" in tags_param["description"]
    assert "total is the de-duplicated count before offset/limit" in tags_param["description"]
    assert tags_param["schema"]["anyOf"][0]["type"] == "array"
    assert tags_param["schema"]["anyOf"][0]["items"]["type"] == "string"


def test_assets_openapi_exposes_non_nullable_response_tags_and_tag_validation(
    assets_api_client,
) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    schemas = response.json()["components"]["schemas"]

    link_tags_schema = schemas["AssetItemLinkResponse"]["properties"]["tags"]
    assert link_tags_schema["type"] == "array"
    assert link_tags_schema["default"] == []
    assert "anyOf" not in link_tags_schema

    create_name_schema = schemas["AssetItemTagCreate"]["properties"]["name"]
    assert create_name_schema["maxLength"] == 255
    assert create_name_schema["pattern"] == r"^[^\r\n\t\x00-\x1f\x7f]+$"
    assert "case-folded" in create_name_schema["description"]

    add_tag_name_schema = (
        schemas["AddTagsRequest"]["properties"]["tag_names"]["items"]
    )
    assert add_tag_name_schema["maxLength"] == 255
    assert add_tag_name_schema["pattern"] == r"^[^\r\n\t\x00-\x1f\x7f]+$"

    bulk_pairs_schema = schemas["BulkRemoveAssetTagsRequest"]["properties"]["pairs"]
    assert bulk_pairs_schema["maxItems"] == 100


def test_assets_tags_bulk_remove_rejects_more_than_100_pairs(assets_api_client) -> None:
    response = assets_api_client.post(
        "/assets/tags/bulk-remove",
        json={
            "pairs": [
                {"asset_item_id": index + 1, "tag_ids": [1]} for index in range(101)
            ]
        },
    )

    assert response.status_code == 422
    assert "100" in response.text


@pytest.mark.run_benchmark
async def test_assets_tags_bulk_remove_100_assets_uses_fewer_than_ten_queries(
    assets_api_client,
    async_db_test,
    record_property,
) -> None:
    tag_names = [f"bulk-tag-{index}" for index in range(5)]
    assets = await _seed_tagged_assets(
        async_db_test,
        [
            {
                "title": f"Bulk Asset {index}",
                "identity_key": f"bulk-query-count-{index}",
                "tags": tag_names,
            }
            for index in range(100)
        ],
    )
    tags = (
        (await async_db_test.execute(select(AssetItemTagModel)))
        .scalars()
        .all()
    )
    tag_ids = [tag.id for tag in tags if tag.name in tag_names]
    query_count = 0

    def count_queries(*_args) -> None:
        nonlocal query_count
        query_count += 1

    engine = async_db_test.bind.sync_engine
    event.listen(engine, "before_cursor_execute", count_queries)
    try:
        started_at = perf_counter()
        response = assets_api_client.post(
            "/assets/tags/bulk-remove",
            json={
                "pairs": [
                    {"asset_item_id": asset.id, "tag_ids": tag_ids} for asset in assets
                ]
            },
        )
        elapsed = perf_counter() - started_at
    finally:
        event.remove(engine, "before_cursor_execute", count_queries)

    assert response.status_code == 200
    assert query_count < 10
    record_property("bulk_remove_100_assets_latency_seconds", elapsed)
    record_property("bulk_remove_100_assets_query_count", query_count)
