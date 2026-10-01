"""Tests for the YouTube thumbnail HTTP fetch client."""

from contextlib import contextmanager
from unittest.mock import MagicMock

from fast_domain.assets.services import thumbnail_fetch_client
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

    def test_rejects_oversized_response(self, monkeypatch):
        client = YoutubeThumbnailFetchClient()
        response = MagicMock()
        response.status_code = 200
        response.headers = {"content-type": "image/jpeg"}
        response.iter_bytes.return_value = [b"too large"]
        http_client = MagicMock()
        http_client.stream.return_value.__enter__.return_value = response

        @contextmanager
        def fake_http_client(**kwargs):
            yield http_client

        monkeypatch.setattr(
            thumbnail_fetch_client,
            "validate_external_fetch_url",
            lambda url, **kwargs: url,
        )
        monkeypatch.setattr(
            thumbnail_fetch_client,
            "build_guarded_httpx_client",
            fake_http_client,
        )

        # The max_size check happens during streaming; test with a very small limit
        result = client.fetch_one(
            "https://img.youtube.com/vi/test/maxresdefault.jpg",
            allowed_hosts=["img.youtube.com"],
            max_size=1,  # 1 byte - will reject any real image
        )
        assert result is None
