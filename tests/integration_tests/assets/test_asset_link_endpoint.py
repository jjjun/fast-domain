def test_create_link_asset_minimal(assets_api_client):
    response = assets_api_client.post(
        "/assets/links",
        json={
            "title": "Official Site",
            "url": "https://example.com/official",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["item"]["title"] == "Official Site"
    assert data["item"]["type"] == "link"
    assert data["item"]["url"] == "https://example.com/official"
    assert data["item"]["link_type"] == "other"


def test_create_link_asset_duplicate_identity_rejected(assets_api_client):
    response1 = assets_api_client.post(
        "/assets/links",
        json={
            "title": "Original Link",
            "url": "https://example.com/identity?a=1&utm_source=test",
        },
    )
    assert response1.status_code == 200

    response2 = assets_api_client.post(
        "/assets/links",
        json={
            "title": "Duplicate Link",
            "url": "https://example.com/identity?a=1",
        },
    )

    assert response2.status_code == 400
    assert "Asset identity already exists" in response2.json()["detail"]


def test_update_link_asset_duplicate_identity_rejected(assets_api_client):
    first = assets_api_client.post(
        "/assets/links",
        json={"title": "First", "url": "https://example.com/first"},
    )
    second = assets_api_client.post(
        "/assets/links",
        json={"title": "Second", "url": "https://example.com/second"},
    )

    update_response = assets_api_client.patch(
        f"/assets/items/{second.json()['item']['id']}",
        json={
            "type": "link",
            "url": "https://example.com/first",
        },
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert update_response.status_code == 400
    assert "Asset identity already exists" in update_response.json()["detail"]


def test_delete_link_asset(assets_api_client):
    create_response = assets_api_client.post(
        "/assets/links",
        json={"title": "Delete Test", "url": "https://example.com/delete"},
    )
    item_id = create_response.json()["item"]["id"]

    delete_response = assets_api_client.delete(f"/assets/items/{item_id}")

    assert delete_response.status_code == 200
    assert delete_response.json()["message"] == "Asset item deleted successfully"

    get_response = assets_api_client.get(f"/assets/items/{item_id}")
    assert get_response.status_code == 404
