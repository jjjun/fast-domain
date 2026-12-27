from __future__ import annotations

import pytest


def test_assets_items_openapi_exposes_repeatable_ids_filter(openapi_schema) -> None:
    parameters = openapi_schema["paths"]["/assets/items"]["get"]["parameters"]
    ids_param = next(param for param in parameters if param["name"] == "ids")

    assert "at most 100" in ids_param["description"].lower()
    assert ids_param["schema"]["anyOf"][0]["type"] == "array"
    assert ids_param["schema"]["anyOf"][0]["items"]["type"] == "integer"


def test_assets_items_openapi_exposes_visibility_filter(openapi_schema) -> None:
    parameters = openapi_schema["paths"]["/assets/items"]["get"]["parameters"]
    assert any(param["name"] == "visibility" for param in parameters)


def test_assets_items_openapi_exposes_license_metadata(openapi_schema) -> None:
    data = openapi_schema
    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    assert any(param["name"] == "license_status" for param in parameters)

    schemas = data["components"]["schemas"]
    link_response_props = schemas["AssetItemLinkResponse"]["properties"]
    update_props = schemas["AssetItemUpdate"]["properties"]
    for field in ("license_status", "license_url", "license_note", "attribution"):
        assert field in link_response_props
        assert field in update_props


def test_assets_items_openapi_exposes_repeatable_exclude_source_filter(
    openapi_schema,
) -> None:
    parameters = openapi_schema["paths"]["/assets/items"]["get"]["parameters"]
    exclude_source_param = next(
        param for param in parameters if param["name"] == "exclude_source"
    )

    assert "Repeat to exclude multiple origins" in exclude_source_param["description"]
    assert exclude_source_param["schema"]["anyOf"][0]["type"] == "array"
    assert exclude_source_param["schema"]["anyOf"][0]["items"]["type"] == "string"


def test_assets_items_openapi_exposes_repeatable_source_filter(
    openapi_schema,
) -> None:
    parameters = openapi_schema["paths"]["/assets/items"]["get"]["parameters"]
    source_param = next(param for param in parameters if param["name"] == "source")

    assert "OR semantics" in source_param["description"]
    assert source_param["schema"]["anyOf"][0]["type"] == "array"
    assert source_param["schema"]["anyOf"][0]["items"]["type"] == "string"


def test_assets_items_openapi_exposes_tags_filter(openapi_schema) -> None:
    data = openapi_schema
    parameters = data["paths"]["/assets/items"]["get"]["parameters"]
    tags_param = next(param for param in parameters if param["name"] == "tags")

    assert "Multiple values use OR semantics" in tags_param["description"]
    assert "case-insensitive" in tags_param["description"]
    assert "total is the de-duplicated count before offset/limit" in tags_param["description"]
    assert tags_param["schema"]["anyOf"][0]["type"] == "array"
    assert tags_param["schema"]["anyOf"][0]["items"]["type"] == "string"


def test_assets_openapi_exposes_non_nullable_response_tags_and_tag_validation(
    openapi_schema,
) -> None:
    schemas = openapi_schema["components"]["schemas"]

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


# (path, method) -> (operation id, summary, description, tag) of the routes that
# upload, delete and serve the YouTube thumbnail and the link screenshot.
# FastAPI generates these entries from the name, the docstring and the
# parameters of each route function. They are recorded as they are today, so
# that a change of them is noticed.
_IMAGE_SUBRESOURCE_OPERATIONS = {
    ("/assets/youtubes/{item_id}/thumbnail", "put"): (
        "upload_youtube_thumbnail_assets_youtubes__item_id__thumbnail_put",
        "Upload Youtube Thumbnail",
        "Upload or replace a YouTube asset's thumbnail image.",
        "assets",
    ),
    ("/assets/youtubes/{item_id}/thumbnail", "delete"): (
        "delete_youtube_thumbnail_assets_youtubes__item_id__thumbnail_delete",
        "Delete Youtube Thumbnail",
        "Delete a YouTube asset's thumbnail file.",
        "assets",
    ),
    ("/assets/links/{item_id}/screenshot", "put"): (
        "upload_link_screenshot_assets_links__item_id__screenshot_put",
        "Upload Link Screenshot",
        "Upload or replace a Link asset's screenshot image.",
        "assets",
    ),
    ("/assets/links/{item_id}/screenshot", "delete"): (
        "delete_link_screenshot_assets_links__item_id__screenshot_delete",
        "Delete Link Screenshot",
        "Delete a Link asset's screenshot file.",
        "assets",
    ),
    ("/media/assets/{item_id}/thumbnail", "get"): (
        "serve_asset_thumbnail_media_assets__item_id__thumbnail_get",
        "Serve Asset Thumbnail",
        "Serve a YouTube asset's thumbnail image.",
        "media",
    ),
    ("/media/assets/{item_id}/screenshot", "get"): (
        "serve_asset_screenshot_media_assets__item_id__screenshot_get",
        "Serve Asset Screenshot",
        "Serve a Link asset's screenshot image.",
        "media",
    ),
}


@pytest.mark.parametrize(
    ("path", "method"),
    [
        pytest.param(path, method, id=f"{method}-{path}")
        for path, method in _IMAGE_SUBRESOURCE_OPERATIONS
    ],
)
def test_assets_openapi_describes_the_image_subresource_routes(
    openapi_schema, path: str, method: str
) -> None:
    operation_id, summary, description, tag = _IMAGE_SUBRESOURCE_OPERATIONS[
        (path, method)
    ]
    assert set(openapi_schema["paths"][path]) == (
        {"get"} if method == "get" else {"put", "delete"}
    )
    operation = openapi_schema["paths"][path][method]

    assert operation["operationId"] == operation_id
    assert operation["summary"] == summary
    assert operation["description"] == description
    assert operation["tags"] == [tag]
    # Query parameters are added by the authentication dependency of the router,
    # so only the path parameters are the route's own.
    assert [
        parameter
        for parameter in operation["parameters"]
        if parameter["in"] == "path"
    ] == [
        {
            "in": "path",
            "name": "item_id",
            "required": True,
            "schema": {"title": "Item Id", "type": "integer"},
        }
    ]
    assert set(operation["responses"]) == {"200", "422"}
    assert operation["responses"]["200"]["content"] == {"application/json": {"schema": {}}}
    assert operation["responses"]["422"]["content"] == {
        "application/json": {
            "schema": {"$ref": "#/components/schemas/HTTPValidationError"}
        }
    }
    if method != "put":
        assert "requestBody" not in operation
        return
    body_schema_name = f"Body_{operation_id}"
    assert operation["requestBody"] == {
        "content": {
            "multipart/form-data": {
                "schema": {"$ref": f"#/components/schemas/{body_schema_name}"}
            }
        },
        "required": True,
    }
    body_schema = openapi_schema["components"]["schemas"][body_schema_name]
    assert body_schema["type"] == "object"
    assert body_schema["required"] == ["file"]
    assert set(body_schema["properties"]) == {"file"}
    assert body_schema["properties"]["file"]["type"] == "string"
