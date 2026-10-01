import tracemalloc
from unittest.mock import AsyncMock, Mock, patch

import pytest

from fast_domain.assets.strategies.link_strategy import LinkStrategy

pytestmark = pytest.mark.anyio


@pytest.fixture
def link_strategy():
    return LinkStrategy(timeout=5)


@pytest.fixture
def mock_html():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Test Page Title</title>
        <meta property="og:title" content="OG Title">
        <meta property="og:site_name" content="Example Site">
        <meta property="og:description" content="This is a test page">
        <meta name="description" content="Meta description">
    </head>
    <body>
        <h1>Page Heading</h1>
    </body>
    </html>
    """


class TestLinkStrategyMetadata:
    async def test_fetch_metadata_success(self, link_strategy, mock_html):
        with patch.object(
            link_strategy,
            "_fetch_from_url_async",
            new=AsyncMock(
                return_value={
                    "title": "OG Title",
                    "site_name": "Example Site",
                    "description": "This is a test page",
                }
            ),
        ):
            result = await link_strategy.fetch_metadata_async(url="https://example.com")

            assert result is not None
            assert result["title"] == "OG Title"
            assert result["site_name"] == "Example Site"
            assert result["description"] == "This is a test page"

    async def test_fetch_metadata_fallback_on_error(self, link_strategy):
        with patch.object(
            link_strategy,
            "_fetch_from_url_async",
            new=AsyncMock(side_effect=Exception("Connection error")),
        ):
            result = await link_strategy.fetch_metadata_async(url="https://example.com")

            assert result is not None
            assert result["title"] == ""
            assert result["site_name"] == "example.com"
            assert result["description"] == ""

    def test_is_valid_url(self, link_strategy):
        assert link_strategy._is_valid_url("https://example.com") is True
        assert link_strategy._is_valid_url("http://example.com") is True
        assert link_strategy._is_valid_url("ftp://example.com") is False
        assert link_strategy._is_valid_url("not a url") is False
        assert link_strategy._is_valid_url("") is False

    async def test_bounded_response_stops_after_the_first_excessive_chunk(self, link_strategy):
        class Response:
            headers = {}

            def __init__(self):
                self.consumed = 0

            async def aiter_bytes(self):
                for _ in range(100 * 1024):
                    chunk = b"x" * 1024
                    self.consumed += len(chunk)
                    yield chunk

        response = Response()
        tracemalloc.start()
        with pytest.raises(ValueError, match="exceeds max size"):
            await link_strategy._read_bounded_response_bytes(response, max_bytes=8 * 1024)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        assert response.consumed == 9 * 1024
        assert peak < 64 * 1024

    async def test_bounded_response_rejects_excessive_content_length(self, link_strategy):
        class Response:
            headers = {"content-length": str(100 * 1024 * 1024)}

            def aiter_bytes(self):
                raise AssertionError("response body should not be consumed")

        with pytest.raises(ValueError, match="exceeds max size"):
            await link_strategy._read_bounded_response_bytes(Response(), max_bytes=8 * 1024)


class TestLinkStrategyCreateWithMetadata:
    async def test_create_asset_with_auto_title(self, link_strategy, mock_html):
        mock_service = Mock()
        mock_service.asset_repo = Mock()
        mock_service.asset_repo.get_by_identity = AsyncMock(return_value=None)
        mock_service.session = Mock()
        mock_service.session.add = Mock()
        mock_service.session.flush = AsyncMock()
        mock_service.session.commit = AsyncMock()
        mock_service.session.refresh = AsyncMock()
        mock_service.session.rollback = AsyncMock()

        async def mock_fetch_metadata_async(**kwargs):
            return {
                "title": "OG Title",
                "site_name": "Example Site",
                "description": "This is a test page",
            }

        with patch.object(
            link_strategy,
            "fetch_metadata_async",
            new=AsyncMock(side_effect=mock_fetch_metadata_async),
        ):

            await link_strategy.create_asset(
                service=mock_service,
                title=None,
                url="https://example.com",
                link_type="official_site",
            )

            asset_item = mock_service.session.add.call_args_list[0][0][0]
            assert asset_item.title == "OG Title"

    async def test_create_asset_with_manual_override(self, link_strategy):
        mock_service = Mock()
        mock_service.asset_repo = Mock()
        mock_service.asset_repo.get_by_identity = AsyncMock(return_value=None)
        mock_service.session = Mock()
        mock_service.session.add = Mock()
        mock_service.session.flush = AsyncMock()
        mock_service.session.commit = AsyncMock()
        mock_service.session.refresh = AsyncMock()
        mock_service.session.rollback = AsyncMock()

        with patch.object(
            link_strategy,
            "fetch_metadata_async",
            new=AsyncMock(
                return_value={
                    "title": "Fetched Title",
                    "site_name": "Fetched Site",
                    "description": "Fetched Description",
                }
            ),
        ):
            await link_strategy.create_asset(
                service=mock_service,
                title="Manual Title",
                url="https://example.com",
                link_type="review",
                site_name="Manual Site",
                description="Manual Description",
            )

            asset_item = mock_service.session.add.call_args_list[0][0][0]
            link_model = mock_service.session.add.call_args_list[1][0][0]

            assert asset_item.title == "Manual Title"
            assert link_model.site_name == "Manual Site"
            assert link_model.description == "Manual Description"
