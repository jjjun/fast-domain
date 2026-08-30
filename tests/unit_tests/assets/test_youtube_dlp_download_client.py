from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadMode
from fast_domain.assets.services.youtube_download_client import (
    YoutubeDlpDownloadClient,
    YoutubeDownloadFailureKind,
    classify_youtube_download_failure,
    sanitize_download_error,
)
from fast_domain.config import config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS, EgressProfile


def test_run_audio_builds_expected_ytdlp_command(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "yt-dlp-test")
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio")
    monkeypatch.setattr(config.assets, "youtube_download_audio_ext", "m4a")
    monkeypatch.setattr(config.assets, "youtube_download_js_runtime", "node-test")
    monkeypatch.setattr(config.assets, "youtube_download_timeout_seconds", 123)
    output = tmp_path / "audio.m4a"

    def fake_run(command, **kwargs):
        output.write_bytes(b"audio")
        assert command == [
            "yt-dlp-test",
            "--no-playlist",
            "-f",
            "bestaudio",
            "-o",
            str(tmp_path / "audio.%(ext)s"),
            "--js-runtimes",
            "node-test",
            "-x",
            "--audio-format",
            "m4a",
            "--",
            "https://example.com/watch?v=1",
        ]
        assert kwargs["timeout"] == 123

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient()._run_audio(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
        )

    assert result == (output, "bestaudio")


def test_run_single_adds_merge_output_format_when_enabled(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "yt-dlp-test")
    monkeypatch.setattr(config.assets, "youtube_download_container", "mp4")
    monkeypatch.setattr(config.assets, "youtube_download_js_runtime", "node-test")
    output = tmp_path / "download.mp4"

    def fake_run(command, **kwargs):
        output.write_bytes(b"video")
        assert command == [
            "yt-dlp-test",
            "--no-playlist",
            "-f",
            "bestvideo+bestaudio",
            "-o",
            str(tmp_path / "download.%(ext)s"),
            "--js-runtimes",
            "node-test",
            "--merge-output-format",
            "mp4",
            "--",
            "https://example.com/watch?v=1",
        ]

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient()._run_single(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
            prefix="download",
            format_selector="bestvideo+bestaudio",
            merge=True,
        )

    assert result == (output, "bestvideo+bestaudio")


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


def test_run_audio_retries_gvs_failure_with_configured_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio/best")
    monkeypatch.setattr(
        config.assets,
        "youtube_download_fallback_format",
        "best[height<=360][ext=mp4]/bestaudio/best",
    )
    attempts: list[str] = []
    output = tmp_path / "audio.m4a"

    def fake_run(command, **kwargs):
        selector = command[command.index("-f") + 1]
        attempts.append(selector)
        if len(attempts) == 1:
            raise subprocess.CalledProcessError(
                returncode=1,
                cmd=command,
                stderr="ERROR: HTTP Error 403: Forbidden while downloading fragment 1",
            )
        output.write_bytes(b"audio")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient()._run_audio(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
        )

    assert attempts == [
        "bestaudio/best",
        "best[height<=360][ext=mp4]/bestaudio/best",
    ]
    assert result == (output, "best[height<=360][ext=mp4]/bestaudio/best")


def test_run_audio_fallback_discards_failed_attempt_artifacts(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio/best")
    monkeypatch.setattr(
        config.assets,
        "youtube_download_fallback_format",
        "best[height<=360][ext=mp4]/bestaudio/best",
    )
    failed_output = tmp_path / "audio.webm"
    fallback_output = tmp_path / "audio.m4a"
    attempts = 0

    def fake_run(command, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            failed_output.write_bytes(b"failed-output-is-larger")
            raise subprocess.CalledProcessError(
                returncode=1,
                cmd=command,
                stderr="ERROR: HTTP Error 403: Forbidden while downloading fragment 1",
            )
        fallback_output.write_bytes(b"fallback")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient()._run_audio(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
        )

    assert result == (fallback_output, "best[height<=360][ext=mp4]/bestaudio/best")
    assert not failed_output.exists()


def test_download_returns_used_format_selectors(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio/best")
    monkeypatch.setattr(
        config.assets,
        "youtube_download_fallback_format",
        "best[height<=360][ext=mp4]/bestaudio/best",
    )
    output = tmp_path / "audio.m4a"
    attempts = 0

    def fake_run(command, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise subprocess.CalledProcessError(
                returncode=1,
                cmd=command,
                stderr="ERROR: HTTP Error 403: Forbidden while downloading fragment 1",
            )
        output.write_bytes(b"audio")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient().download(
            SimpleNamespace(youtube_url="https://example.com/watch?v=1"),
            mode=YoutubeDownloadMode.AUDIO_ONLY,
            output_dir=tmp_path,
        )

    assert result.audio_path == output
    assert result.format_selectors == {
        "audio": "best[height<=360][ext=mp4]/bestaudio/best"
    }


def test_run_audio_does_not_retry_gvs_failure_without_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_fallback_format", None)
    run = Mock(
        side_effect=subprocess.CalledProcessError(
            returncode=1,
            cmd=["yt-dlp"],
            stderr="ERROR: HTTP Error 403: Forbidden while downloading fragment 1",
        )
    )

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        run,
    ):
        with pytest.raises(RuntimeError, match="HTTP Error 403"):
            YoutubeDlpDownloadClient()._run_audio(
                "https://example.com/watch?v=1",
                temp_dir=tmp_path,
            )

    assert run.call_count == 1


def test_run_and_find_output_classifies_untruncated_combined_output(tmp_path):
    stderr = "progress " + ("x" * 3000)
    stdout = "[download] fragment 1 failed with HTTP Error 403: Forbidden"
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=subprocess.CalledProcessError(
            returncode=1,
            cmd=["yt-dlp"],
            stderr=stderr,
            output=stdout,
        ),
    ):
        with pytest.raises(RuntimeError) as error:
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == YoutubeDownloadFailureKind.GVS_FORBIDDEN


def test_build_ytdlp_command_uses_explicit_node_path(monkeypatch):
    monkeypatch.setattr(
        config.assets, "youtube_download_js_runtime", "node:/opt/node/bin/node"
    )

    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert command[command.index("--js-runtimes") + 1] == "node:/opt/node/bin/node"


def test_build_ytdlp_command_adds_po_token_provider_arguments(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        config.assets,
        "youtube_download_po_token_provider_base_url",
        "http://127.0.0.1:5516",
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client._require_po_token_provider_ready",
        lambda: None,
    )

    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert "youtube:player_client=mweb" in command
    assert "youtubepot-bgutilhttp:base_url=http://127.0.0.1:5516" in command


def test_run_audio_passes_assets_proxy_in_environment_without_command_credentials(
    monkeypatch, tmp_path
):
    monkeypatch.setitem(
        config.egress.profiles,
        EGRESS_PROFILE_ASSETS,
        EgressProfile(proxy_url="http://user:secret@127.0.0.1:8888", proxy_required=True),
    )
    output = tmp_path / "audio.m4a"

    def fake_run(command, **kwargs):
        output.write_bytes(b"audio")
        assert "--proxy" not in command
        assert "user:secret" not in " ".join(command)
        assert kwargs["env"]["HTTPS_PROXY"] == "http://user:secret@127.0.0.1:8888"

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=fake_run,
    ):
        result = YoutubeDlpDownloadClient()._run_audio(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
        )

    assert result == (output, "bestaudio/best")


def test_build_ytdlp_command_fails_closed_when_po_token_provider_is_unavailable(
    monkeypatch,
):
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client.collect_youtube_download_info",
        lambda: SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="bgutil-ytdlp-pot-provider",
                    status="unavailable",
                )
            ]
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="PO Token support is enabled but unavailable: bgutil-ytdlp-pot-provider",
    ):
        YoutubeDlpDownloadClient._build_ytdlp_command(
            "https://example.com/watch?v=1",
            format_selector="best",
            output_template="download.%(ext)s",
        )


def test_po_token_provider_readiness_is_probed_once_per_download(monkeypatch, tmp_path):
    from fast_domain.info import cache, runtime_tools

    cache.reset_info_caches()
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio")
    monkeypatch.setattr(config.assets, "youtube_download_fallback_format", "worst")
    monkeypatch.setattr(config.assets, "youtube_download_video_format", "bestvideo")
    monkeypatch.setattr(
        runtime_tools,
        "_collect_runtime_tool_info",
        lambda **kwargs: SimpleNamespace(name=kwargs["name"], status="ok"),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_python_package_info",
        lambda *, name: SimpleNamespace(name=name, status="ok"),
    )
    monkeypatch.setattr(
        runtime_tools,
        "_collect_bgutil_provider_plugin_info",
        lambda: SimpleNamespace(name="bgutil-ytdlp-pot-provider", status="ok"),
    )
    provider_calls = 0

    def fake_provider_info():
        nonlocal provider_calls
        provider_calls += 1
        return SimpleNamespace(name="bgutil-ytdlp-pot-provider-server", status="ok")

    monkeypatch.setattr(
        runtime_tools, "_collect_bgutil_provider_info", fake_provider_info
    )

    audio_output = tmp_path / "audio.m4a"
    video_output = tmp_path / "video.mp4"
    audio_attempts = 0

    def fake_run(command, **kwargs):
        nonlocal audio_attempts
        output_template = command[command.index("-o") + 1]
        if "audio" in output_template:
            audio_attempts += 1
            if audio_attempts == 1:
                raise subprocess.CalledProcessError(
                    returncode=1,
                    cmd=command,
                    stderr="ERROR: HTTP Error 403: Forbidden while downloading fragment 1",
                )
            audio_output.write_bytes(b"audio")
        else:
            video_output.write_bytes(b"video")

    try:
        with patch(
            "fast_domain.assets.services.youtube_download_client.subprocess.run",
            side_effect=fake_run,
        ):
            result = YoutubeDlpDownloadClient().download(
                SimpleNamespace(youtube_url="https://example.com/watch?v=1"),
                mode=YoutubeDownloadMode.SPLIT_AV,
                output_dir=tmp_path,
            )
    finally:
        cache.reset_info_caches()

    assert result.audio_path == audio_output
    assert result.video_path == video_output
    assert audio_attempts == 2
    assert provider_calls == 1


def test_run_and_find_output_ignores_partial_and_metadata_files(tmp_path):
    client = YoutubeDlpDownloadClient()
    (tmp_path / "download.part").write_bytes(b"partial" * 10)
    (tmp_path / "download.json").write_bytes(b"metadata" * 10)
    small = tmp_path / "download.webm"
    large = tmp_path / "download.mp4"
    small.write_bytes(b"small")
    large.write_bytes(b"large-output")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        return_value=Mock(),
    ):
        result = client._run_and_find_output(
            ["yt-dlp", "https://example.com/watch?v=1"],
            temp_dir=tmp_path,
            prefix="download",
        )

    assert result == large


def test_run_and_find_output_reports_missing_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "missing-ytdlp")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=FileNotFoundError(),
    ):
        with pytest.raises(RuntimeError, match="yt-dlp binary not found: missing-ytdlp"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["missing-ytdlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_reports_timeout(tmp_path):
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["yt-dlp"], timeout=1),
    ):
        with pytest.raises(RuntimeError, match="yt-dlp download timed out"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_reports_stderr_on_failure(tmp_path):
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        side_effect=subprocess.CalledProcessError(
            returncode=1,
            cmd=["yt-dlp"],
            stderr="download rejected",
        ),
    ):
        with pytest.raises(RuntimeError, match="download rejected"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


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


def test_run_and_find_output_requires_output_file(tmp_path):
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.run",
        return_value=Mock(),
    ):
        with pytest.raises(RuntimeError, match="did not produce an output file"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )
