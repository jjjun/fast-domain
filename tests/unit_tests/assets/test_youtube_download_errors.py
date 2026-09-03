from __future__ import annotations

import pytest

from fast_domain.assets.services.youtube_download_errors import (
    YoutubeDownloadFailureKind,
    classify_youtube_download_failure,
    sanitize_download_error,
)


@pytest.mark.parametrize(
    ("error", "expected_kind"),
    [
        ("ERROR: HTTP Error 429: Too Many Requests", YoutubeDownloadFailureKind.RATE_LIMITED),
        (
            "ERROR: Sign in to confirm you're not a bot",
            YoutubeDownloadFailureKind.BOT_CHECK,
        ),
        (
            "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1",
            YoutubeDownloadFailureKind.GVS_FORBIDDEN,
        ),
        (
            "ERROR: Requested format is not available",
            YoutubeDownloadFailureKind.FORMAT_UNAVAILABLE,
        ),
        ("ERROR: No video formats found", YoutubeDownloadFailureKind.FORMAT_UNAVAILABLE),
        ("ERROR: Private video", YoutubeDownloadFailureKind.PERMANENT),
        ("ERROR: Video unavailable", YoutubeDownloadFailureKind.PERMANENT),
        ("ERROR: This video has been removed", YoutubeDownloadFailureKind.PERMANENT),
        ("ERROR: This is a members-only video", YoutubeDownloadFailureKind.PERMANENT),
        (
            "[info] some title does not pass filter (duration < 600), skipping ..",
            YoutubeDownloadFailureKind.PERMANENT,
        ),
        (
            "ERROR: Sign in to confirm you're not a bot\nERROR: Video unavailable",
            YoutubeDownloadFailureKind.BOT_CHECK,
        ),
        (
            "ERROR: HTTP Error 429: Too Many Requests\nERROR: Video unavailable",
            YoutubeDownloadFailureKind.RATE_LIMITED,
        ),
        (
            "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1\n"
            "ERROR: Private video",
            YoutubeDownloadFailureKind.PERMANENT,
        ),
        ("ERROR: extractor failed", YoutubeDownloadFailureKind.UNKNOWN),
    ],
)
def test_classify_youtube_download_failure(error, expected_kind):
    assert classify_youtube_download_failure(error) == expected_kind


def test_sanitize_download_error_redacts_proxy_credentials_and_tokens():
    error = sanitize_download_error(
        'proxy=http://user:secret@example.test:8080 po_token=private-token "poToken": "another-token"'
    )

    assert "secret" not in error
    assert "private-token" not in error
    assert "another-token" not in error
    assert "http://***@example.test:8080" in error
    assert "po_token=***" in error


def test_sanitize_download_error_redacts_non_http_credentialed_urls():
    error = sanitize_download_error("redis://user:hunter2@redis.internal:6379 unreachable")

    assert "hunter2" not in error
    assert "redis://***@redis.internal:6379" in error


def test_sanitize_download_error_redacts_password_only_proxy_url():
    error = sanitize_download_error(
        "connection failed: http://:s3cr3t-token@proxy.internal:8888"
    )

    assert "s3cr3t-token" not in error
    assert "http://***@proxy.internal:8888" in error


def test_sanitize_download_error_redacts_access_token_and_key_params():
    error = sanitize_download_error("access_token=abc123 key=AIzaSyXYZ")

    assert "abc123" not in error
    assert "AIzaSyXYZ" not in error
    assert "access_token=***" in error
    assert "key=***" in error


def test_sanitize_download_error_redacts_json_access_token_form():
    error = sanitize_download_error('{"access_token": "abcSECRET123"}')

    assert "abcSECRET123" not in error
    assert '"access_token": "***"' in error
