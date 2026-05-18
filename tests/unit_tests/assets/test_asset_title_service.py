from io import BytesIO

from fastapi import UploadFile

from fast_domain.assets.services.asset_title_service import AssetTitleService


def test_resolve_upload_title_prefers_explicit_title() -> None:
    file = UploadFile(filename="fallback-name.mp3", file=BytesIO(b"data"))

    title = AssetTitleService.resolve_upload_title(
        provided_title="  Explicit Title  ",
        file=file,
        asset_label="Audio",
    )

    assert title == "Explicit Title"


def test_resolve_upload_title_uses_filename_stem_when_title_missing() -> None:
    file = UploadFile(filename="sample-track.final.mp3", file=BytesIO(b"data"))

    title = AssetTitleService.resolve_upload_title(
        provided_title="   ",
        file=file,
        asset_label="Audio",
    )

    assert title == "sample-track.final"


def test_resolve_upload_title_falls_back_to_asset_label_when_filename_missing() -> None:
    file = UploadFile(filename="", file=BytesIO(b"data"))

    title = AssetTitleService.resolve_upload_title(
        provided_title=None,
        file=file,
        asset_label="Image",
    )

    assert title == "Uploaded Image"


def test_resolve_role_title_prefers_explicit_title() -> None:
    title = AssetTitleService.resolve_role_title(
        provided_title="  Custom Poster  ",
        parent_title="Movie",
        role_label="main",
        asset_label="image",
    )

    assert title == "Custom Poster"


def test_resolve_role_title_combines_parent_role_and_asset_label() -> None:
    title = AssetTitleService.resolve_role_title(
        provided_title=None,
        parent_title="My Item",
        role_label="thumbnail",
        asset_label="image",
    )

    assert title == "My Item thumbnail image"


def test_resolve_role_title_omits_general_role_label() -> None:
    title = AssetTitleService.resolve_role_title(
        provided_title="",
        parent_title="My Item",
        role_label="main",
        asset_label="image",
        general_role_labels={"main", "default"},
    )

    assert title == "My Item image"


def test_resolve_role_title_falls_back_to_asset_label() -> None:
    title = AssetTitleService.resolve_role_title(
        provided_title=None,
        parent_title=" ",
        role_label=None,
        asset_label="video",
    )

    assert title == "video"
