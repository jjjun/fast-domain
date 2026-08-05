from fast_domain.assets.api.media import _asset_media_headers
from fast_domain.assets.models.asset_item import AssetVisibility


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
