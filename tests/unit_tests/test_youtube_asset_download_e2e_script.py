from __future__ import annotations

import argparse
from datetime import date

import pytest

from fast_domain.scripts import youtube_asset_download_e2e as script
from fast_domain.scripts._asset_e2e_client import parse_json_stdout


def test_parse_modes_deduplicates_and_preserves_order() -> None:
    assert script.parse_modes("normal,audio_only,normal,split_av") == [
        "normal",
        "audio_only",
        "split_av",
    ]


def test_parse_modes_expands_all() -> None:
    assert script.parse_modes("normal,all,normal") == list(
        script.DOWNLOAD_MODE_URL_FIELDS
    )


def test_parse_modes_rejects_unknown_mode() -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        script.parse_modes("normal,unknown")


def test_config_from_args_uses_default_sample_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args([])

    config = script.config_from_args(args)

    assert config.youtube_url == script.SAMPLE_YOUTUBE_URLS[0]


def test_config_from_args_can_select_second_sample_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args(["--sample-index", "2"])

    config = script.config_from_args(args)

    assert config.youtube_url == script.SAMPLE_YOUTUBE_URLS[1]


def test_config_from_args_prefers_explicit_youtube_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args(
        [
            "--sample-index",
            "2",
            "--youtube-url",
            "https://www.youtube.com/watch?v=explicit",
        ]
    )

    config = script.config_from_args(args)

    assert config.youtube_url == "https://www.youtube.com/watch?v=explicit"


def test_ytdlp_version_age_days_parses_release_date() -> None:
    assert script._yt_dlp_version_age_days(
        "2026.01.01", today=date(2026, 4, 2)
    ) == 91


def test_ensure_youtube_download_ready_rejects_stale_ytdlp(monkeypatch) -> None:
    runtime_info = {
        "app": {"root_path": "C:/project"},
        "assets": {
            "youtube_download": {
                "enabled": True,
                "status": "ok",
                "tools": [
                    {
                        "name": "yt-dlp",
                        "resolved_path": "C:/tools/yt-dlp.exe",
                        "version": "2026.01.01",
                    },
                    {
                        "name": "node",
                        "resolved_path": "C:/tools/node.exe",
                        "version": "v26.5.0",
                    },
                    {
                        "name": "yt-dlp-ejs",
                        "resolved_path": None,
                        "version": "0.8.0",
                    },
                ],
            }
        },
    }
    response = type(
        "Response",
        (),
        {"status_code": 200, "json": lambda self: runtime_info},
    )()
    client = type(
        "Client",
        (),
        {
            "base_url": "http://localhost:8111",
            "get": lambda self, *_args, **_kwargs: response,
        },
    )()
    monkeypatch.setattr(script, "_yt_dlp_version_age_days", lambda _version: 91)

    with pytest.raises(script.CheckFailure, match="update yt-dlp"):
        script.ensure_youtube_download_ready(client)


def test_verify_download_urls_for_mode_requires_expected_fields() -> None:
    item = {
        "download_content_url": None,
        "download_audio_content_url": "/media/assets/1/download/audio",
        "download_video_content_url": "/media/assets/1/download/video",
    }

    assert script.verify_download_urls_for_mode(item, mode="split_av") == [
        "/media/assets/1/download/audio",
        "/media/assets/1/download/video",
    ]


def test_verify_download_urls_for_mode_rejects_stale_unexpected_field() -> None:
    item = {
        "download_content_url": "/media/assets/1/download",
        "download_audio_content_url": "/media/assets/1/download/audio",
        "download_video_content_url": None,
    }

    with pytest.raises(script.CheckFailure, match="should be empty"):
        script.verify_download_urls_for_mode(item, mode="audio_only")


def test_parse_json_stdout_reads_last_non_empty_line() -> None:
    assert parse_json_stdout('noise\n{"purged_count": 1}\n') == {
        "purged_count": 1
    }


def test_verify_purge_result_accepts_target_file_deleted() -> None:
    script.verify_purge_result(
        {
            "retention_days": 0,
            "results": [
                {
                    "asset_id": 10,
                    "status": "purged",
                    "file_deleted": True,
                }
            ],
        },
        asset_id=10,
    )


def test_verify_purge_result_rejects_missing_file_delete() -> None:
    with pytest.raises(script.CheckFailure, match="file_deleted=true"):
        script.verify_purge_result(
            {
                "retention_days": 0,
                "results": [
                    {
                        "asset_id": 10,
                        "status": "purged",
                        "file_deleted": False,
                    }
                ],
            },
            asset_id=10,
        )


def _check_config(*, purge: bool = True, keep_on_failure: bool = False) -> script.CheckConfig:
    return script.CheckConfig(
        base_url="http://localhost:8111",
        email="admin@localhost",
        password="admin123",
        youtube_url=script.SAMPLE_YOUTUBE_URLS[0],
        modes=["normal"],
        title_prefix="test",
        timeout_seconds=30,
        media_probe_bytes=1024,
        purge=purge,
        keep_on_failure=keep_on_failure,
    )


def test_cleanup_asset_after_failure_soft_deletes_and_purges(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        script,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        script,
        "purge_asset",
        lambda client, *, asset_id: calls.append(("purge", asset_id)),
    )

    script.cleanup_asset_after_failure(
        object(),
        _check_config(),
        asset_id=10,
        soft_deleted=False,
    )

    assert calls == [("soft_delete", 10), ("purge", 10)]


def test_cleanup_asset_after_failure_respects_keep_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        script,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        script,
        "purge_asset",
        lambda client, *, asset_id: calls.append(("purge", asset_id)),
    )

    script.cleanup_asset_after_failure(
        object(),
        _check_config(keep_on_failure=True),
        asset_id=10,
        soft_deleted=False,
    )

    assert calls == []
