from __future__ import annotations

import argparse

import pytest

from fast_domain.scripts import _asset_e2e_client
from fast_domain.scripts import video_asset_verification_e2e as script
from fast_domain.scripts._asset_e2e_client import parse_json_stdout


def test_parse_cases_expands_all_and_deduplicates() -> None:
    assert script.parse_cases("omitted-video,all,omitted-video") == list(script.CASE_NAMES)


def test_parse_cases_rejects_unknown_case() -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        script.parse_cases("omitted-video,unknown")


def test_config_from_args_uses_default_cases() -> None:
    parser = script.build_parser()
    args = parser.parse_args([])

    config = script.config_from_args(args)

    assert config.cases == list(script.DEFAULT_CASES)
    assert config.generate_fixtures is True


def test_fixture_paths_uses_expected_names(tmp_path) -> None:
    paths = script.fixture_paths(tmp_path)

    assert paths.video_mp4 == tmp_path / "video_mp4_cfr30_h264_aac.mp4"
    assert paths.mixed_video_mp4 == tmp_path / "video_mp4_mixedfps_concat.mp4"
    assert paths.audio_mp3 == tmp_path / "audio_mp3_sample.mp3"
    assert paths.image_png == tmp_path / "image_png_sample.png"
    assert paths.video_webm == tmp_path / "video_webm_vp9.webm"
    assert paths.video_mov == tmp_path / "video_mov_prores.mov"


def test_ensure_fixtures_reports_missing_when_generation_disabled(tmp_path) -> None:
    paths = script.fixture_paths(tmp_path)

    with pytest.raises(script.CheckFailure, match="fixture file"):
        script.ensure_fixtures(paths, generate=False, ffmpeg_binary="ffmpeg")


def test_assert_video_verified_accepts_measured_metadata() -> None:
    script.assert_video_verified(
        {
            "verification_status": "verified",
            "width": 160,
            "height": 120,
            "fps": 30,
            "duration_ms": 1000,
            "codec": "h264",
        }
    )


def test_assert_video_verified_requires_mismatch_when_expected() -> None:
    with pytest.raises(script.CheckFailure, match="verification_status"):
        script.assert_video_verified(
            {
                "verification_status": "verified",
                "width": 160,
                "height": 120,
                "fps": 30,
                "duration_ms": 1000,
                "codec": "h264",
            },
            expect_mismatch=True,
        )


def test_assert_video_verified_rejects_missing_codec() -> None:
    with pytest.raises(script.CheckFailure, match="codec"):
        script.assert_video_verified(
            {
                "verification_status": "mismatch",
                "width": 160,
                "height": 120,
                "fps": 30,
                "duration_ms": 1000,
                "codec": "",
            }
        )


def _check_config(*, purge: bool = True, keep_on_failure: bool = False) -> script.CheckConfig:
    return script.CheckConfig(
        base_url="http://localhost:8111",
        email="admin@localhost",
        password="admin123",
        fixture_dir=script.default_fixture_dir(),
        cases=["omitted-video"],
        title_prefix="test",
        timeout_seconds=30,
        media_probe_bytes=1024,
        purge=purge,
        keep_on_failure=keep_on_failure,
        generate_fixtures=True,
        ffmpeg_binary="ffmpeg",
    )


def test_cleanup_asset_soft_deletes_and_purges(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        _asset_e2e_client,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        _asset_e2e_client,
        "purge_asset",
        lambda client, *, asset_id: {"retention_days": 0, "results": []},
    )
    monkeypatch.setattr(
        _asset_e2e_client,
        "verify_purge_result",
        lambda result, *, asset_id, require_file_deleted=True: calls.append(
            ("purge", asset_id)
        ),
    )

    soft_deleted = script.cleanup_asset(
        object(),
        _check_config(),
        asset_id=10,
        soft_deleted=False,
    )

    assert soft_deleted is True
    assert calls == [("soft_delete", 10), ("purge", 10)]


def test_cleanup_asset_respects_keep_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        _asset_e2e_client,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        _asset_e2e_client,
        "purge_asset",
        lambda client, *, asset_id: calls.append(("purge", asset_id)),
    )

    soft_deleted = script.cleanup_asset(
        object(),
        _check_config(keep_on_failure=True),
        asset_id=10,
        soft_deleted=False,
    )

    assert soft_deleted is False
    assert calls == []


def test_parse_json_stdout_reads_last_non_empty_json_line() -> None:
    assert parse_json_stdout('noise\n{"purged_count": 1}\n') == {
        "purged_count": 1
    }
