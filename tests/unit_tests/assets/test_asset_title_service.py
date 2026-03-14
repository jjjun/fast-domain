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
