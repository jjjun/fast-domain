from __future__ import annotations

import pytest


@pytest.mark.parametrize("field", ["source", "exclude_source", "tags"])
def test_list_asset_items_accepts_100_filter_values(assets_api_client, field):
    params = [(field, f"{field}-{index}") for index in range(100)]

    response = assets_api_client.get("/assets/items", params=params)

    assert response.status_code == 200


@pytest.mark.parametrize("field", ["source", "exclude_source", "tags"])
def test_list_asset_items_rejects_more_than_100_filter_values(assets_api_client, field):
    params = [(field, f"{field}-{index}") for index in range(101)]

    response = assets_api_client.get("/assets/items", params=params)

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["source", "exclude_source", "tags"])
def test_list_asset_items_rejects_overlong_filter_values(assets_api_client, field):
    response = assets_api_client.get("/assets/items", params={field: "x" * 300})

    assert response.status_code == 422


def test_list_asset_items_counts_unique_source_values_after_deduplication(
    assets_api_client,
):
    response = assets_api_client.get(
        "/assets/items",
        params=[("source", "same-source")] * 101,
    )

    assert response.status_code == 200
