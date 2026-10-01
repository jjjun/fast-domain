from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository


def _create_link_asset(assets_api_client, **payload):
    data = {
        "title": "Official Site",
        "url": "https://example.com/official",
    }
    data.update(payload)
    return assets_api_client.post("/assets/links", json=data)


async def _seed_duplicate_link_assets(async_db_test, identity_key: str):
    deleted_asset = AssetItemModel(
        title="Deleted Link",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
    )
    async_db_test.add(deleted_asset)
    await async_db_test.flush()
    deleted_asset.deleted_at = datetime.now(timezone.utc)
    async_db_test.add(
        AssetItemLinkModel(
            asset_item_id=deleted_asset.id,
            url=identity_key,
            link_type="official_site",
        )
    )

    active_asset = AssetItemModel(
        title="Active Link",
        type=AssetType.LINK,
        identity_type="normalized_url",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
    )
    async_db_test.add(active_asset)
    await async_db_test.flush()
    async_db_test.add(
        AssetItemLinkModel(
            asset_item_id=active_asset.id,
            url=identity_key,
            link_type="official_site",
        )
    )
    await async_db_test.commit()
    return deleted_asset, active_asset


def test_create_link_asset_minimal(assets_api_client):
    response = _create_link_asset(assets_api_client)

    assert response.status_code == 200
    data = response.json()
    assert data["item"]["title"] == "Official Site"
    assert data["item"]["type"] == "link"
    assert data["item"]["url"] == "https://example.com/official"
    assert data["item"]["link_type"] == "other"


def test_create_link_asset_full(assets_api_client):
    response = _create_link_asset(
        assets_api_client,
        title="Anime Review",
        url="https://example.com/review/anime123",
        link_type="review",
        site_name="Anime Review Site",
        description="Detailed review article",
        note="Helpful article",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["item"]["title"] == "Anime Review"
    assert data["item"]["link_type"] == "review"
    assert data["item"]["site_name"] == "Anime Review Site"
    assert data["item"]["description"] == "Detailed review article"
    assert data["item"]["note"] == "Helpful article"


def test_create_link_asset_all_link_types(assets_api_client):
    link_types = [
        "official_site",
        "review",
        "reference",
        "goods",
        "wiki",
        "streaming",
        "news",
        "social",
        "other",
    ]

    for idx, link_type in enumerate(link_types):
        response = _create_link_asset(
            assets_api_client,
            title=f"Test Link {link_type} {idx}",
            url=f"https://example.com/{link_type}",
            link_type=link_type,
        )

        assert response.status_code == 200
        assert response.json()["item"]["link_type"] == link_type


def test_create_link_asset_missing_url(assets_api_client):
    response = assets_api_client.post(
        "/assets/links",
        json={"title": "Official Site"},
    )

    assert response.status_code == 422


def test_create_link_asset_invalid_link_type(assets_api_client):
    response = _create_link_asset(
        assets_api_client,
        url="https://example.com",
        link_type="invalid_type",
    )

    assert response.status_code == 422
    assert "link_type must be one of" in response.json()["detail"]


def test_create_link_asset_invalid_url(assets_api_client):
    response = _create_link_asset(
        assets_api_client,
        title="Broken Link",
        url="not-a-valid-url",
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "url must be a valid http or https URL"


def test_create_link_asset_duplicate_title(assets_api_client):
    response1 = _create_link_asset(
        assets_api_client,
        title="Duplicate Title",
        url="https://example.com/1",
    )
    response2 = _create_link_asset(
        assets_api_client,
        title="Duplicate Title",
        url="https://example.com/2",
    )

    assert response1.status_code == 200
    assert response2.status_code == 200
    assert response1.json()["item"]["id"] != response2.json()["item"]["id"]


def test_create_link_asset_duplicate_identity_rejected(assets_api_client):
    response1 = _create_link_asset(
        assets_api_client,
        title="Original Link",
        url="https://example.com/identity?a=1&utm_source=test",
    )
    assert response1.status_code == 200

    response2 = _create_link_asset(
        assets_api_client,
        title="Duplicate Link",
        url="https://example.com/identity?a=1",
    )

    assert response2.status_code == 400
    assert "Asset identity already exists" in response2.json()["detail"]


def test_update_link_asset_rejects_type_specific_fields(assets_api_client):
    first = _create_link_asset(
        assets_api_client,
        title="First",
        url="https://example.com/first",
    )
    second = _create_link_asset(
        assets_api_client,
        title="Second",
        url="https://example.com/second",
    )

    update_response = assets_api_client.patch(
        f"/assets/items/{second.json()['item']['id']}",
        json={
            "url": "https://example.com/first",
        },
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert update_response.status_code == 422
    assert any(
        detail["type"] == "extra_forbidden" and detail["loc"][-1] == "url"
        for detail in update_response.json()["detail"]
    )


def test_update_link_asset(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Before Update",
        url="https://example.com/before",
        link_type="reference",
    )
    item_id = create_response.json()["item"]["id"]

    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "title": "After Update",
            "note": "Update Note",
        },
    )

    assert update_response.status_code == 200
    data = update_response.json()
    assert data["item"]["title"] == "After Update"
    assert data["item"]["url"] == "https://example.com/before"
    assert data["item"]["link_type"] == "reference"
    assert data["item"]["note"] == "Update Note"


@pytest.mark.asyncio
async def test_patch_link_asset_persists_common_fields(
    assets_api_client,
    async_db_test,
):
    create_response = _create_link_asset(
        assets_api_client,
        title="Before Patch",
        url="https://example.com/patch-persist",
        note="before note",
        visibility="authenticated",
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "title": "After Patch",
            "note": "after note",
            "visibility": "public",
        },
    )

    assert update_response.status_code == 200
    updated_item = update_response.json()["item"]
    assert updated_item["title"] == "After Patch"
    assert updated_item["note"] == "after note"
    assert updated_item["visibility"] == "public"

    get_response = assets_api_client.get(f"/assets/items/{item_id}")
    assert get_response.status_code == 200
    fetched_item = get_response.json()["item"]
    assert fetched_item["title"] == "After Patch"
    assert fetched_item["note"] == "after note"
    assert fetched_item["visibility"] == "public"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.title == "After Patch"
    assert stored_item.note == "after note"
    assert stored_item.visibility.value == "public"


@pytest.mark.asyncio
async def test_patch_active_asset_ignores_matching_soft_deleted_identity(
    assets_api_client,
    async_db_test,
):
    _deleted_asset, active_asset = await _seed_duplicate_link_assets(
        async_db_test,
        "https://example.com/shared-soft-deleted-identity",
    )

    response = assets_api_client.patch(
        f"/assets/items/{active_asset.id}",
        json={"title": "Updated Active Link"},
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "Updated Active Link"


@pytest.mark.asyncio
async def test_put_link_asset_persists_common_fields(
    assets_api_client,
    async_db_test,
):
    create_response = _create_link_asset(
        assets_api_client,
        title="Before Put",
        url="https://example.com/put-persist",
        note="before note",
        visibility="authenticated",
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    update_response = assets_api_client.put(
        f"/assets/items/{item_id}",
        json={
            "title": "After Put",
            "note": "after put note",
            "visibility": "public",
        },
    )

    assert update_response.status_code == 200
    updated_item = update_response.json()["item"]
    assert updated_item["title"] == "After Put"
    assert updated_item["note"] == "after put note"
    assert updated_item["visibility"] == "public"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.title == "After Put"
    assert stored_item.note == "after put note"
    assert stored_item.visibility.value == "public"


def test_get_link_asset(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Get Test",
        url="https://example.com/get",
        link_type="wiki",
        site_name="Wiki Site",
    )
    item_id = create_response.json()["item"]["id"]

    get_response = assets_api_client.get(f"/assets/items/{item_id}")

    assert get_response.status_code == 200
    data = get_response.json()
    assert data["item"]["title"] == "Get Test"
    assert data["item"]["type"] == "link"
    assert data["item"]["url"] == "https://example.com/get"
    assert data["item"]["link_type"] == "wiki"
    assert data["item"]["site_name"] == "Wiki Site"


def test_list_link_assets(assets_api_client):
    assets_api_client.post("/assets/links", json={"title": "Link 1", "url": "https://example.com/1"})
    assets_api_client.post("/assets/links", json={"title": "Link 2", "url": "https://example.com/2"})

    response = assets_api_client.get("/assets/items?type=link")

    assert response.status_code == 200
    data = response.json()
    link_items = [item for item in data["items"] if item["type"] == "link"]
    assert len(link_items) >= 2
    assert all(item["deleted_at"] is None for item in link_items)


def test_list_link_assets_q_matches_title_and_note(assets_api_client):
    title_match = _create_link_asset(
        assets_api_client,
        title="Needle Title",
        url="https://example.com/title-match",
        note="unrelated note",
    )
    note_match = _create_link_asset(
        assets_api_client,
        title="Different Title",
        url="https://example.com/note-match",
        note="contains needle in note",
    )
    no_match = _create_link_asset(
        assets_api_client,
        title="No Match",
        url="https://example.com/no-match",
        note="also unrelated",
    )

    response = assets_api_client.get("/assets/items?type=link&q=needle")

    assert title_match.status_code == 200
    assert note_match.status_code == 200
    assert response.status_code == 200

    returned_ids = [item["id"] for item in response.json()["items"]]
    assert title_match.json()["item"]["id"] in returned_ids
    assert note_match.json()["item"]["id"] in returned_ids
    assert no_match.json()["item"]["id"] not in returned_ids


def test_list_link_assets_deleted_only_returns_soft_deleted_items(assets_api_client):
    active = _create_link_asset(
        assets_api_client,
        title="Active Link",
        url="https://example.com/active-link",
    )
    deleted = _create_link_asset(
        assets_api_client,
        title="Deleted Link",
        url="https://example.com/deleted-link",
    )
    deleted_id = deleted.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{deleted_id}")
    response = assets_api_client.get("/assets/items?type=link&deleted_only=true")

    assert active.status_code == 200
    assert deleted.status_code == 200
    assert delete_response.status_code == 200
    assert response.status_code == 200

    data = response.json()
    returned_ids = [item["id"] for item in data["items"]]
    deleted_item = next(item for item in data["items"] if item["id"] == deleted_id)
    assert deleted_id in returned_ids
    assert active.json()["item"]["id"] not in returned_ids
    assert deleted_item["deleted_at"] is not None


def test_list_assets_include_count_false_returns_null_total_and_same_items(
    assets_api_client,
):
    first = _create_link_asset(
        assets_api_client,
        title="Count Link A",
        url="https://example.com/count-link-a",
    )
    second = _create_link_asset(
        assets_api_client,
        title="Count Link B",
        url="https://example.com/count-link-b",
    )

    default_response = assets_api_client.get("/assets/items?type=link")
    no_count_response = assets_api_client.get("/assets/items?type=link&include_count=false")

    assert first.status_code == 200
    assert second.status_code == 200
    assert default_response.status_code == 200
    assert no_count_response.status_code == 200

    default_data = default_response.json()
    no_count_data = no_count_response.json()
    assert isinstance(default_data["total"], int)
    assert default_data["total"] >= 2
    assert no_count_data["total"] is None
    assert no_count_data["items"] == default_data["items"]


def test_list_assets_include_count_false_with_deleted_only_returns_soft_deleted(
    assets_api_client,
):
    active = _create_link_asset(
        assets_api_client,
        title="Active No Count",
        url="https://example.com/active-no-count",
    )
    deleted = _create_link_asset(
        assets_api_client,
        title="Deleted No Count",
        url="https://example.com/deleted-no-count",
    )
    deleted_id = deleted.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{deleted_id}")
    response = assets_api_client.get(
        "/assets/items?type=link&deleted_only=true&include_count=false"
    )

    assert active.status_code == 200
    assert delete_response.status_code == 200
    assert response.status_code == 200

    data = response.json()
    returned_ids = [item["id"] for item in data["items"]]
    assert data["total"] is None
    assert deleted_id in returned_ids
    assert active.json()["item"]["id"] not in returned_ids
    assert all(item["deleted_at"] is not None for item in data["items"])


def test_delete_link_asset_response_includes_deleted_at(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Delete Response Test",
        url="https://example.com/delete-response",
    )
    item_id = create_response.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{item_id}")

    assert delete_response.status_code == 200
    assert delete_response.json()["item"]["deleted_at"] is not None


def test_list_link_assets_excludes_soft_deleted_items_by_default(assets_api_client):
    active = _create_link_asset(
        assets_api_client,
        title="Visible Link",
        url="https://example.com/visible-link",
    )
    deleted = _create_link_asset(
        assets_api_client,
        title="Hidden Link",
        url="https://example.com/hidden-link",
    )
    deleted_id = deleted.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{deleted_id}")
    response = assets_api_client.get("/assets/items?type=link")

    assert active.status_code == 200
    assert deleted.status_code == 200
    assert delete_response.status_code == 200
    assert response.status_code == 200

    data = response.json()
    returned_ids = [item["id"] for item in data["items"]]
    assert active.json()["item"]["id"] in returned_ids
    assert deleted_id not in returned_ids


def test_assets_items_openapi_exposes_asset_type_enum(assets_api_client):
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    data = response.json()

    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    order_by_param = next(param for param in parameters if param["name"] == "order_by")
    q_param = next(param for param in parameters if param["name"] == "q")
    type_param = next(param for param in parameters if param["name"] == "type")
    deleted_only_param = next(param for param in parameters if param["name"] == "deleted_only")
    include_count_param = next(param for param in parameters if param["name"] == "include_count")

    assert order_by_param["schema"]["anyOf"][0]["$ref"] == "#/components/schemas/AssetItemRepositoryOrderBy"
    assert order_by_param["schema"]["anyOf"][1]["type"] == "null"
    assert order_by_param["schema"]["default"] == "id:asc"
    assert q_param["description"] == "Filter by title or note"
    assert q_param["schema"]["anyOf"][0]["type"] == "string"
    assert q_param["schema"]["anyOf"][1]["type"] == "null"
    schema = type_param["schema"]
    assert schema["anyOf"][0]["$ref"] == "#/components/schemas/AssetType"
    assert schema["anyOf"][1]["type"] == "null"
    assert deleted_only_param["schema"]["type"] == "boolean"
    assert include_count_param["schema"]["type"] == "boolean"
    assert include_count_param["schema"]["default"] is True
    assert data["components"]["schemas"]["AssetType"]["enum"] == [
        "audio",
        "video",
        "image",
        "youtube",
        "link",
    ]
    assert data["components"]["schemas"]["AssetItemRepositoryOrderBy"]["enum"] == [
        "id:asc",
        "id:desc",
        "title:asc",
        "title:desc",
        "created_at:asc",
        "created_at:desc",
        "updated_at:asc",
        "updated_at:desc",
        "deleted_at:asc",
        "deleted_at:desc",
    ]


def test_delete_link_asset(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Delete Test",
        url="https://example.com/delete",
    )
    item_id = create_response.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{item_id}")

    assert delete_response.status_code == 200
    assert delete_response.json()["message"] == "Asset item deleted successfully"

    get_response = assets_api_client.get(f"/assets/items/{item_id}")
    assert get_response.status_code == 404


def test_restore_link_asset(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Restore Test",
        url="https://example.com/restore",
    )
    item_id = create_response.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{item_id}")
    restore_response = assets_api_client.post(f"/assets/items/{item_id}/restore")
    get_response = assets_api_client.get(f"/assets/items/{item_id}")

    assert delete_response.status_code == 200
    assert restore_response.status_code == 200
    assert restore_response.json()["message"] == "Asset item restored successfully"
    assert get_response.status_code == 200
    assert get_response.json()["item"]["id"] == item_id


def test_restore_link_asset_rejects_active_item(assets_api_client):
    create_response = _create_link_asset(
        assets_api_client,
        title="Already Active",
        url="https://example.com/active",
    )
    item_id = create_response.json()["item"]["id"]

    restore_response = assets_api_client.post(f"/assets/items/{item_id}/restore")

    assert restore_response.status_code == 400
    assert restore_response.json()["detail"] == "Asset item is not deleted"


@pytest.mark.asyncio
async def test_restore_link_asset_conflicts_with_active_duplicate(
    assets_api_client,
    async_db_test,
):
    deleted_asset, active_asset = await _seed_duplicate_link_assets(
        async_db_test,
        "https://example.com/shared-restore-identity",
    )

    response = assets_api_client.post(f"/assets/items/{deleted_asset.id}/restore")

    assert response.status_code == 409
    assert "active asset already has identity" in response.json()["detail"]
    await async_db_test.refresh(deleted_asset)
    assert deleted_asset.deleted_at is not None
    active_assets = (
        await async_db_test.execute(
            select(AssetItemModel).where(
                AssetItemModel.identity_type == deleted_asset.identity_type,
                AssetItemModel.identity_key == deleted_asset.identity_key,
                AssetItemModel.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    assert [asset.id for asset in active_assets] == [active_asset.id]
