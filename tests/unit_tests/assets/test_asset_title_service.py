from io import BytesIO

import pytest
from fastapi import UploadFile

from fast_domain.assets.services.asset_title_service import AssetTitleService


@pytest.mark.parametrize(
    ("resolver", "kwargs", "expected"),
    [
        pytest.param(
            AssetTitleService.resolve_upload_title,
            {
                "provided_title": "  Explicit Title  ",
                "file": UploadFile(filename="fallback-name.mp3", file=BytesIO(b"data")),
                "asset_label": "Audio",
            },
            "Explicit Title",
            id="upload-explicit-title",
        ),
        pytest.param(
            AssetTitleService.resolve_upload_title,
            {
                "provided_title": "   ",
                "file": UploadFile(
                    filename="sample-track.final.mp3", file=BytesIO(b"data")
                ),
                "asset_label": "Audio",
            },
            "sample-track.final",
            id="upload-filename-stem",
        ),
        pytest.param(
            AssetTitleService.resolve_upload_title,
            {
                "provided_title": None,
                "file": UploadFile(filename="", file=BytesIO(b"data")),
                "asset_label": "Image",
            },
            "Uploaded Image",
            id="upload-asset-label-fallback",
        ),
        pytest.param(
            AssetTitleService.resolve_role_title,
            {
                "provided_title": "  Custom Poster  ",
                "parent_title": "Movie",
                "role_label": "main",
                "asset_label": "image",
            },
            "Custom Poster",
            id="role-explicit-title",
        ),
        pytest.param(
            AssetTitleService.resolve_role_title,
            {
                "provided_title": None,
                "parent_title": "My Item",
                "role_label": "thumbnail",
                "asset_label": "image",
            },
            "My Item thumbnail image",
            id="role-combines-parent-role-and-asset",
        ),
        pytest.param(
            AssetTitleService.resolve_role_title,
            {
                "provided_title": "",
                "parent_title": "My Item",
                "role_label": "main",
                "asset_label": "image",
                "general_role_labels": {"main", "default"},
            },
            "My Item image",
            id="role-omits-general-label",
        ),
        pytest.param(
            AssetTitleService.resolve_role_title,
            {
                "provided_title": None,
                "parent_title": " ",
                "role_label": None,
                "asset_label": "video",
            },
            "video",
            id="role-asset-label-fallback",
        ),
    ],
)
def test_title_resolution(resolver, kwargs, expected) -> None:
    assert resolver(**kwargs) == expected
