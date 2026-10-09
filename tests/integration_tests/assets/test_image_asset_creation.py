import pytest

from tests.fixtures.images import image_file


@pytest.fixture
def sample_image():
    return image_file(size=(100, 100))



def test_create_image_asset_with_dimensions(assets_api_client, configure_upload_dirs, sample_image):
    response = assets_api_client.post(
        "/assets/images",
        files={"file": ("test_image.png", sample_image, "image/png")},
        data={
            "title": "Test Image with Size",
            "width": 100,
            "height": 100,
            "note": "Test note",
            "meta": "{}",
        },
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["title"] == "Test Image with Size"
    assert item["type"] == "image"
    assert item["width"] == 100
    assert item["height"] == 100
    assert item["note"] == "Test note"
    assert item["content_url"] == f"/media/assets/{item['id']}"
    assert item["visibility"] == "authenticated"
    assert item["size_bytes"] > 0


def test_create_image_asset_auto_detect_size(assets_api_client, configure_upload_dirs, sample_image):
    response = assets_api_client.post(
        "/assets/images",
        files={"file": ("test_image.png", sample_image, "image/png")},
        data={
            "title": "Test Image Auto Size",
            "width": 0,
            "height": 0,
            "note": "",
            "meta": "{}",
        },
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["title"] == "Test Image Auto Size"
    assert item["width"] == 100
    assert item["height"] == 100


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [("document.pdf", "application/pdf"), ("document.png", "image/png")],
)
def test_create_image_asset_rejects_pdf_content(
    assets_api_client,
    configure_upload_dirs,
    filename,
    content_type,
):
    response = assets_api_client.post(
        "/assets/images",
        files={"file": (filename, b"%PDF-1.7 not an image", content_type)},
        data={"title": "PDF disguised as image", "width": 1, "height": 1},
    )

    assert response.status_code in {400, 422}


def test_create_image_asset_enforces_configured_format_with_dimensions(
    assets_api_client,
    configure_upload_dirs,
    monkeypatch,
    sample_image,
):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "image_allowed_formats", ["JPEG"])
    response = assets_api_client.post(
        "/assets/images",
        files={"file": ("photo.png", sample_image, "image/png")},
        data={"title": "Disallowed image format", "width": 100, "height": 100},
    )

    assert response.status_code in {400, 422}


def test_create_image_asset_generates_title_from_filename(
    assets_api_client,
    configure_upload_dirs,
    sample_image,
):
    response = assets_api_client.post(
        "/assets/images",
        files={"file": ("cover-art.png", sample_image, "image/png")},
        data={
            "width": 100,
            "height": 100,
            "note": "",
            "meta": "{}",
        },
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "cover-art"


def test_create_image_asset_with_group_override(
    assets_api_client,
    configure_upload_dirs,
    sample_image,
):
    response = assets_api_client.post(
        "/assets/images",
        files={"file": ("cover-art.png", sample_image, "image/png")},
        data={
            "group": "anime",
            "width": 100,
            "height": 100,
            "note": "",
            "meta": "{}",
        },
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["content_url"] == f"/media/assets/{item['id']}"


def test_create_image_asset_duplicate_title(assets_api_client, configure_upload_dirs, sample_image):
    response1 = assets_api_client.post(
        "/assets/images",
        files={"file": ("test1.png", sample_image, "image/png")},
        data={
            "title": "Duplicate Title Test",
            "width": 100,
            "height": 100,
        },
    )
    assert response1.status_code == 200

    sample_image.seek(0)

    response2 = assets_api_client.post(
        "/assets/images",
        files={"file": ("test2.png", image_file(size=(100, 100), color="blue"), "image/png")},
        data={
            "title": "Duplicate Title Test",
            "width": 100,
            "height": 100,
        },
    )

    assert response2.status_code == 200
    assert response1.json()["item"]["id"] != response2.json()["item"]["id"]


def test_create_image_asset_duplicate_content_hash_rejected(
    assets_api_client,
    configure_upload_dirs,
    sample_image,
):
    response1 = assets_api_client.post(
        "/assets/images",
        files={"file": ("test1.png", sample_image, "image/png")},
        data={
            "title": "Image Identity 1",
            "width": 100,
            "height": 100,
        },
    )
    assert response1.status_code == 200

    sample_image.seek(0)
    response2 = assets_api_client.post(
        "/assets/images",
        files={"file": ("test2.png", sample_image, "image/png")},
        data={
            "title": "Image Identity 2",
            "width": 100,
            "height": 100,
        },
    )

    assert response2.status_code == 400
    assert "Asset identity already exists" in response2.json()["detail"]


def test_create_image_asset_missing_file(assets_api_client, configure_upload_dirs):
    response = assets_api_client.post(
        "/assets/images",
        data={
            "title": "No File Test",
            "width": 100,
            "height": 100,
        },
    )

    assert response.status_code == 422
