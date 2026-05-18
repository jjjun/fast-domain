from types import SimpleNamespace

import pytest

from fast_domain.assets.observability import (
    THUMBNAIL_STATUS_EMPTY,
    THUMBNAIL_STATUS_MISSING,
    THUMBNAIL_STATUS_READY,
    determine_thumbnail_status,
    is_valid_http_url,
    live_asset_source_urls,
    normalize_observed_urls,
    refresh_thumbnail_observability,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/image.jpg", True),
        (" http://example.com ", True),
        ("ftp://example.com/image.jpg", False),
        ("https:///missing-host", False),
        ("", False),
        (None, False),
    ],
)
def test_is_valid_http_url(url, expected):
    assert is_valid_http_url(url) is expected


def test_normalize_observed_urls_trims_drops_empty_and_deduplicates():
    assert normalize_observed_urls([" a ", "", "a", None, "b"]) == ["a", "b"]


def test_normalize_observed_urls_can_require_http_urls():
    assert normalize_observed_urls(
        ["https://example.com/a", "not-url", "http://example.com/b"],
        require_http=True,
    ) == ["https://example.com/a", "http://example.com/b"]


def test_live_asset_source_urls_filters_inactive_links_and_deleted_assets():
    active_asset = SimpleNamespace(is_deleted=False)
    deleted_asset = SimpleNamespace(is_deleted=True)
    links = [
        SimpleNamespace(
            is_deleted=False,
            is_current_source=True,
            asset_item_id=1,
            source_url=" https://example.com/ready.jpg ",
            asset_item=active_asset,
        ),
        SimpleNamespace(
            is_deleted=True,
            is_current_source=True,
            asset_item_id=2,
            source_url="https://example.com/deleted-link.jpg",
            asset_item=active_asset,
        ),
        SimpleNamespace(
            is_deleted=False,
            is_current_source=False,
            asset_item_id=3,
            source_url="https://example.com/missing.jpg",
            asset_item=active_asset,
        ),
        SimpleNamespace(
            is_deleted=False,
            is_current_source=True,
            asset_item_id=None,
            source_url="https://example.com/no-asset-id.jpg",
            asset_item=active_asset,
        ),
        SimpleNamespace(
            is_deleted=False,
            is_current_source=True,
            asset_item_id=4,
            source_url="https://example.com/deleted-asset.jpg",
            asset_item=deleted_asset,
        ),
    ]

    assert live_asset_source_urls(links) == {"https://example.com/ready.jpg"}


def test_determine_thumbnail_status():
    live_sources = {"https://example.com/ready.jpg"}

    assert (
        determine_thumbnail_status(source_url=None, live_source_urls=live_sources)
        == THUMBNAIL_STATUS_EMPTY
    )
    assert (
        determine_thumbnail_status(
            source_url=" https://example.com/ready.jpg ",
            live_source_urls=live_sources,
        )
        == THUMBNAIL_STATUS_READY
    )
    assert (
        determine_thumbnail_status(
            source_url="https://example.com/missing.jpg",
            live_source_urls=live_sources,
        )
        == THUMBNAIL_STATUS_MISSING
    )


def test_refresh_thumbnail_observability_updates_parent_counts_and_children():
    parent = SimpleNamespace(
        asset_links=[
            SimpleNamespace(
                is_deleted=False,
                is_current_source=True,
                asset_item_id=1,
                source_url="https://example.com/ready.jpg",
                asset_item=None,
            )
        ]
    )
    children = [
        SimpleNamespace(
            thumbnail_url="https://example.com/child-ready.jpg",
            asset_links=[
                SimpleNamespace(
                    is_deleted=False,
                    is_current_source=True,
                    asset_item_id=2,
                    source_url="https://example.com/child-ready.jpg",
                    asset_item=None,
                )
            ],
        ),
        SimpleNamespace(thumbnail_url="", asset_links=[]),
        SimpleNamespace(thumbnail_url="https://example.com/child-missing.jpg", asset_links=[]),
    ]

    refresh_thumbnail_observability(
        parent,
        raw_urls=[
            "https://example.com/ready.jpg",
            "https://example.com/missing.jpg",
        ],
        ready_count_attr="ready_thumbnail_count",
        missing_count_attr="missing_thumbnail_count",
        has_missing_attr="has_missing_thumbnail",
        children=children,
    )

    assert parent.ready_thumbnail_count == 1
    assert parent.missing_thumbnail_count == 1
    assert parent.has_missing_thumbnail is True
    assert children[0].thumbnail_asset_status == THUMBNAIL_STATUS_READY
    assert children[1].thumbnail_asset_status == THUMBNAIL_STATUS_EMPTY
    assert children[2].thumbnail_asset_status == THUMBNAIL_STATUS_MISSING
