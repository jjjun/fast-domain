from __future__ import annotations

from datetime import datetime, timezone

import pytest

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType


def _asset(
    *,
    title: str,
    identity_key: str,
    source: str,
    deleted: bool = False,
) -> AssetItemModel:
    return AssetItemModel(
        title=title,
        type=AssetType.LINK,
        identity_type="test_source",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
        source=source,
        deleted_at=datetime.now(timezone.utc) if deleted else None,
    )


@pytest.mark.asyncio
async def test_list_asset_sources_returns_active_source_counts(
    assets_api_client,
    async_db_test,
) -> None:
    async_db_test.add_all(
        [
            _asset(title="Admin 1", identity_key="admin-1", source="admin"),
            _asset(title="Admin 2", identity_key="admin-2", source="admin"),
            _asset(title="Ani Dani", identity_key="ani-dani-1", source="ani_dani"),
            _asset(
                title="Deleted Niconico",
                identity_key="ani-niconico-deleted",
                source="ani_niconico",
                deleted=True,
            ),
            _asset(title="Unknown", identity_key="unknown-1", source=""),
        ]
    )
    await async_db_test.commit()

    response = assets_api_client.get("/assets/sources")

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"value": "", "count": 1},
            {"value": "admin", "count": 2},
            {"value": "ani_dani", "count": 1},
        ]
    }


def test_assets_sources_openapi_exposes_response_schema(assets_api_client) -> None:
    response = assets_api_client.get("/openapi.json")

    assert response.status_code == 200
    data = response.json()

    operation = data["paths"]["/assets/sources"]["get"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/AssetSourceListResponse"
    )
    source_schema = data["components"]["schemas"]["AssetSourceResponse"]
    assert source_schema["properties"]["value"]["type"] == "string"
    assert source_schema["properties"]["count"]["type"] == "integer"
