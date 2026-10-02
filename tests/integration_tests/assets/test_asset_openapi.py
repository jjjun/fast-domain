from __future__ import annotations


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
