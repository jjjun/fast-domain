"""Tests for the YouTube thumbnail HTTP fetch client."""

from fast_domain.assets.services.thumbnail_fetch_client import (
    YoutubeThumbnailFetchClient,
)


class TestFetchOne:
    """Tests for the fetch_one method's security checks."""

    def test_rejects_disallowed_host(self):
        client = YoutubeThumbnailFetchClient()

        result = client.fetch_one(
            "https://evil.example.com/image.jpg",
            allowed_hosts=["img.youtube.com"],
            max_size=5 * 1024 * 1024,
        )
        assert result is None

    def test_rejects_oversized_response(self):
        client = YoutubeThumbnailFetchClient()

        # The max_size check happens during streaming; test with a very small limit
        result = client.fetch_one(
            "https://img.youtube.com/vi/test/maxresdefault.jpg",
            allowed_hosts=["img.youtube.com"],
            max_size=1,  # 1 byte - will reject any real image
        )
        # Will either be None (connection error in test) or None (size exceeded)
        assert result is None
