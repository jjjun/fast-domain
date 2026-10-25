from __future__ import annotations

import pytest

from fast_domain.ytdlp.errors import (
    DownloadFailureKind,
    classify_download_failure,
    sanitize_download_error,
)


@pytest.mark.parametrize(
    ("error", "expected_kind"),
    [
        ("ERROR: HTTP Error 429: Too Many Requests", DownloadFailureKind.RATE_LIMITED),
        (
            "ERROR: Sign in to confirm you're not a bot",
            DownloadFailureKind.BOT_CHECK,
        ),
        (
            "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1",
            DownloadFailureKind.GVS_FORBIDDEN,
        ),
        (
            "ERROR: Requested format is not available",
            DownloadFailureKind.FORMAT_UNAVAILABLE,
        ),
        ("ERROR: No video formats found", DownloadFailureKind.FORMAT_UNAVAILABLE),
        ("ERROR: Private video", DownloadFailureKind.PERMANENT),
        ("ERROR: Video unavailable", DownloadFailureKind.PERMANENT),
        ("ERROR: This video has been removed", DownloadFailureKind.PERMANENT),
        ("ERROR: This is a members-only video", DownloadFailureKind.PERMANENT),
        (
            "[info] some title does not pass filter (duration < 600), skipping ..",
            DownloadFailureKind.PERMANENT,
        ),
        (
            "ERROR: Sign in to confirm you're not a bot\nERROR: Video unavailable",
            DownloadFailureKind.BOT_CHECK,
        ),
        (
            "ERROR: HTTP Error 429: Too Many Requests\nERROR: Video unavailable",
            DownloadFailureKind.RATE_LIMITED,
        ),
        (
            "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1\n"
            "ERROR: Private video",
            DownloadFailureKind.PERMANENT,
        ),
        ("ERROR: extractor failed", DownloadFailureKind.UNKNOWN),
    ],
)
def test_classify_download_failure(error, expected_kind):
    assert classify_download_failure(error) == expected_kind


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
    error = sanitize_download_error(
        "redis://user:hunter2@redis.internal:6379 unreachable"
    )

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


def test_sanitize_download_error_removes_control_characters_and_truncates():
    message = "first line\r\nsecond\tline\x00" + ("x" * 3000)

    sanitized = sanitize_download_error(message, max_length=32)

    assert sanitized == "first line second line" + ("x" * 10)
    assert "\n" not in sanitized
    assert "\x00" not in sanitized


def test_sanitize_download_error_redacts_credentials_when_query_splits_authority():
    error = sanitize_download_error("failed http://u:p?x@h:80/path now")

    assert "u:p" not in error
    assert "http://***@h:80/path" in error
