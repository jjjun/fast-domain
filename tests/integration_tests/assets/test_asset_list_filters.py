from __future__ import annotations

from fast_domain.assets.models.asset_item import (
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from tests.integration_tests.assets._tag_filter_support import seed_tagged_assets


async def test_assets_items_tags_query_filters_before_pagination(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_tags_query_total_is_deduped_before_pagination(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_tags_query_combines_with_type_and_source(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_exclude_source_filters_and_updates_total(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_exclude_source_repeats_and_source_intersects(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_source_query_repeats_with_or_semantics(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_license_status_query_narrows_results(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_visibility_query_narrows_results(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_visibility_query_combines_with_type_and_source(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_ids_query_returns_matching_items(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_ids_query_combines_with_type_filter(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_ids_query_ignores_missing_id(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_ids_query_deduplicates_before_counting(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_blank_source_query_preserves_unfiltered_behavior(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_blank_source_mixed_with_value_drops_blank(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_blank_tags_query_preserves_unfiltered_behavior(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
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


async def test_assets_items_response_includes_empty_tags_for_untagged_asset(
    assets_api_client,
    async_db_test,
) -> None:
    assets = await seed_tagged_assets(
        async_db_test,
        [{"title": "Untagged API", "identity_key": "api-untagged-response"}],
    )

    response = assets_api_client.get("/assets/items?order_by=id:asc")

    assert response.status_code == 200
    item = next(item for item in response.json()["items"] if item["id"] == assets[0].id)
    assert item["tags"] == []
