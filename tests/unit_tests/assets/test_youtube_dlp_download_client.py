from __future__ import annotations

import subprocess
from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.services.youtube_download_client import (
    YoutubeDlpDownloadClient,
)
from fast_domain.config import config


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

    assert result == output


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

    assert result == output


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
