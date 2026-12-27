import pytest
from fastapi import HTTPException

from fast_domain.assets.api.media import (
    _asset_media_headers,
    _resolve_and_validate_file_path,
)
from fast_domain.assets.models.asset_item import AssetVisibility
from fast_domain.config import config
from tests.fixtures.upload_tree import STORED_PATHS_WITH_NUL, build_upload_tree


def test_authenticated_media_max_age_is_limited_to_immutable_files(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(
        config.assets,
        "authenticated_media_cache_control",
        "private, max-age=3600",
    )

    assert _asset_media_headers(
        AssetVisibility.AUTHENTICATED, immutable=True
    )["Cache-Control"] == "private, max-age=3600"
    assert _asset_media_headers(
        AssetVisibility.AUTHENTICATED, immutable=False
    )["Cache-Control"] == "private, no-cache"


def test_authenticated_mutable_media_requires_revalidation_directive(monkeypatch):
    from fast_domain.config import config

    for cache_control, expected in (
        ("private, no-store", "private, no-store"),
        ("private, NO-CACHE", "private, NO-CACHE"),
        ("private, max-age = 60", "private, no-cache"),
        ("private", "private, no-cache"),
    ):
        monkeypatch.setattr(
            config.assets,
            "authenticated_media_cache_control",
            cache_control,
        )

        assert _asset_media_headers(
            AssetVisibility.AUTHENTICATED, immutable=False
        )["Cache-Control"] == expected


def test_media_file_path_is_the_stored_file_inside_the_upload_root(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(config.files, "upload_path", str(tree.root))

    resolved = _resolve_and_validate_file_path("assets/youtube/inside.mp4")

    assert resolved == tree.inside.resolve()
    assert resolved == config.files.resolve_storage_path(
        config.data_path, "assets/youtube/inside.mp4"
    )


@pytest.mark.parametrize("stored_path", STORED_PATHS_WITH_NUL)
def test_media_file_path_denies_a_nul_character(tmp_path, monkeypatch, stored_path):
    tree = build_upload_tree(tmp_path)
    monkeypatch.setattr(config.files, "upload_path", str(tree.root))

    with pytest.raises(HTTPException) as exc_info:
        _resolve_and_validate_file_path(stored_path)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Access denied"
