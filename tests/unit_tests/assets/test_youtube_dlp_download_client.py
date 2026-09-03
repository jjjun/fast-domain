from __future__ import annotations

import subprocess
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadMode
from fast_domain.assets.services.youtube_download_client import (
    PROGRESS_LINE_PREFIX,
    PROGRESS_TEMPLATE_ARG,
    YoutubeDlpDownloadClient,
    YoutubeDownloadFailureKind,
    classify_youtube_download_failure,
    sanitize_download_error,
)
from fast_domain.config import config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS, EgressProfile


class FakeStream:
    """Iterable stand-in for a `Popen` pipe, closable like the real thing."""

    def __init__(self, lines):
        self._iter = iter(lines)
        self.closed = False

    def __iter__(self):
        return self._iter

    def close(self):
        self.closed = True


class FakePopen:
    """Stand-in for `subprocess.Popen`, feeding fixed stdout/stderr lines."""

    def __init__(self, *, stdout_lines=(), stderr_lines=(), returncode: int = 0):
        self.stdout = FakeStream(stdout_lines)
        self.stderr = FakeStream(stderr_lines)
        self._returncode = returncode
        self.killed = False
        self._waited = False

    def poll(self):
        return self._returncode if self._waited else None

    def wait(self, timeout=None):
        self._waited = True
        return self._returncode

    def kill(self):
        self.killed = True


class TimeoutThenExitPopen(FakePopen):
    """FakePopen whose first `wait()` call times out; the post-kill wait exits."""

    def __init__(self, *, stdout_lines=(), stderr_lines=(), returncode: int = 0):
        super().__init__(
            stdout_lines=stdout_lines, stderr_lines=stderr_lines, returncode=returncode
        )
        self._wait_calls = 0

    def wait(self, timeout=None):
        self._wait_calls += 1
        if self._wait_calls == 1:
            raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=timeout)
        self._waited = True
        return self._returncode


class BoomStream:
    """Iterable stream that raises after yielding a fixed number of lines,
    simulating a broken pipe read partway through `yt-dlp`'s output."""

    def __init__(self, lines, *, boom_after, exc):
        self._lines = list(lines)
        self._boom_after = boom_after
        self._exc = exc
        self.closed = False

    def __iter__(self):
        for index, line in enumerate(self._lines):
            if index == self._boom_after:
                raise self._exc
            yield line

    def close(self):
        self.closed = True


def test_run_audio_builds_expected_ytdlp_command(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "yt-dlp-test")
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio")
    monkeypatch.setattr(config.assets, "youtube_download_audio_ext", "m4a")
    monkeypatch.setattr(config.assets, "youtube_download_js_runtime", "node-test")
    monkeypatch.setattr(config.assets, "youtube_download_max_file_size_bytes", None)
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert command == [
            "yt-dlp-test",
            "--no-playlist",
            "-f",
            "bestaudio",
            "-o",
            str(tmp_path / "audio.%(ext)s"),
            "--newline",
            "--progress",
            "--progress-template",
            PROGRESS_TEMPLATE_ARG,
            "--js-runtimes",
            "node-test",
            "-x",
            "--audio-format",
            "m4a",
            "--",
            "https://example.com/watch?v=1",
        ]
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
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
    monkeypatch.setattr(config.assets, "youtube_download_max_file_size_bytes", None)
    output = tmp_path / "download.mp4"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"video")
        assert command == [
            "yt-dlp-test",
            "--no-playlist",
            "-f",
            "bestvideo+bestaudio",
            "-o",
            str(tmp_path / "download.%(ext)s"),
            "--newline",
            "--progress",
            "--progress-template",
            PROGRESS_TEMPLATE_ARG,
            "--js-runtimes",
            "node-test",
            "--merge-output-format",
            "mp4",
            "--",
            "https://example.com/watch?v=1",
        ]
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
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


def test_run_audio_retries_gvs_failure_with_configured_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio/best")
    monkeypatch.setattr(
        config.assets,
        "youtube_download_fallback_format",
        "best[height<=360][ext=mp4]/bestaudio/best",
    )
    attempts: list[str] = []
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        selector = command[command.index("-f") + 1]
        attempts.append(selector)
        if len(attempts) == 1:
            return FakePopen(
                stderr_lines=[
                    "ERROR: HTTP Error 403: Forbidden while downloading fragment 1"
                ],
                returncode=1,
            )
        output.write_bytes(b"audio")
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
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

    def fake_popen(command, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            failed_output.write_bytes(b"failed-output-is-larger")
            return FakePopen(
                stderr_lines=[
                    "ERROR: HTTP Error 403: Forbidden while downloading fragment 1"
                ],
                returncode=1,
            )
        fallback_output.write_bytes(b"fallback")
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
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

    def fake_popen(command, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return FakePopen(
                stderr_lines=[
                    "ERROR: HTTP Error 403: Forbidden while downloading fragment 1"
                ],
                returncode=1,
            )
        output.write_bytes(b"audio")
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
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


def test_download_invokes_on_progress_with_stage_per_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "bestaudio")
    monkeypatch.setattr(config.assets, "youtube_download_video_format", "bestvideo")
    events: list[tuple[float, str]] = []

    def fake_popen(command, **kwargs):
        output_template = command[command.index("-o") + 1]
        if "audio" in output_template:
            (tmp_path / "audio.m4a").write_bytes(b"audio")
        else:
            (tmp_path / "video.mp4").write_bytes(b"video")
        return FakePopen(
            stdout_lines=[f"{PROGRESS_LINE_PREFIX}50.0% 500 1000\n"]
        )

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
    ):
        YoutubeDlpDownloadClient().download(
            SimpleNamespace(youtube_url="https://example.com/watch?v=1"),
            mode=YoutubeDownloadMode.SPLIT_AV,
            output_dir=tmp_path,
            on_progress=lambda percent, stage: events.append((percent, stage)),
        )

    assert events == [(50.0, "audio"), (50.0, "video")]


def test_run_audio_does_not_retry_gvs_failure_without_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_fallback_format", None)
    popen = Mock(
        return_value=FakePopen(
            stderr_lines=["ERROR: HTTP Error 403: Forbidden while downloading fragment 1"],
            returncode=1,
        )
    )

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        popen,
    ):
        with pytest.raises(RuntimeError, match="HTTP Error 403"):
            YoutubeDlpDownloadClient()._run_audio(
                "https://example.com/watch?v=1",
                temp_dir=tmp_path,
            )

    assert popen.call_count == 1


def test_run_and_find_output_classifies_untruncated_combined_output(tmp_path):
    stderr = "progress " + ("x" * 3000)
    stdout = "[download] fragment 1 failed with HTTP Error 403: Forbidden"
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(stdout_lines=[stdout], stderr_lines=[stderr], returncode=1),
    ):
        with pytest.raises(RuntimeError) as error:
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == YoutubeDownloadFailureKind.GVS_FORBIDDEN


def test_run_and_find_output_excludes_progress_lines_from_failure_classification(tmp_path):
    progress_line = f"{PROGRESS_LINE_PREFIX}10.0% 100 1000\n"
    stdout_error_line = "[download] fragment 1 failed with HTTP Error 403: Forbidden"

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(
            stdout_lines=[progress_line, stdout_error_line],
            returncode=1,
        ),
    ):
        with pytest.raises(RuntimeError) as error:
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == YoutubeDownloadFailureKind.GVS_FORBIDDEN


def test_run_and_find_output_classifies_match_filter_rejection_as_permanent(tmp_path):
    # `--break-match-filters` rejections are reported by yt-dlp only on
    # stdout, with an empty stderr and a non-zero exit code.
    stdout_lines = [
        "[info] Some Title does not pass filter (duration < 600), skipping ..",
        "Aborting remaining downloads",
    ]
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(stdout_lines=stdout_lines, returncode=101),
    ):
        with pytest.raises(RuntimeError) as error:
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == YoutubeDownloadFailureKind.PERMANENT
    assert "does not pass filter" in str(error.value)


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


def test_build_ytdlp_command_applies_default_max_filesize():
    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert command[command.index("--max-filesize") + 1] == "4294967296"


def test_build_ytdlp_command_omits_max_filesize_when_explicitly_none(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_max_file_size_bytes", None)

    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert "--max-filesize" not in command


def test_build_ytdlp_command_adds_break_match_filters_for_max_duration(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_max_duration_seconds", 600)

    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert command[command.index("--break-match-filters") + 1] == "duration < 600"


def test_build_ytdlp_command_omits_break_match_filters_by_default():
    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://example.com/watch?v=1",
        format_selector="best",
        output_template="download.%(ext)s",
    )

    assert "--break-match-filters" not in command


def test_build_ytdlp_command_adds_po_token_provider_arguments(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        config.assets,
        "youtube_download_po_token_provider_base_url",
        "http://127.0.0.1:5516",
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

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert "--proxy" not in command
        assert "user:secret" not in " ".join(command)
        assert kwargs["env"]["HTTPS_PROXY"] == "http://user:secret@127.0.0.1:8888"
        return FakePopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=fake_popen,
    ):
        result = YoutubeDlpDownloadClient()._run_audio(
            "https://example.com/watch?v=1",
            temp_dir=tmp_path,
        )

    assert result == (output, "bestaudio/best")


def test_download_fails_closed_when_po_token_provider_is_unavailable(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client.collect_po_token_provider_info",
        lambda: [
            SimpleNamespace(
                name="bgutil-ytdlp-pot-provider",
                status="unavailable",
            )
        ],
    )

    with pytest.raises(
        RuntimeError,
        match="PO Token support is enabled but unavailable: bgutil-ytdlp-pot-provider",
    ):
        YoutubeDlpDownloadClient().download(
            SimpleNamespace(youtube_url="https://example.com/watch?v=1"),
            mode=YoutubeDownloadMode.AUDIO_ONLY,
            output_dir=tmp_path,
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

    # Simulate the provider info cache going stale partway through the
    # download (fast-domain#356): the audio stage's fallback retry pushes
    # the cache clock past its TTL before the video stage starts. Since the
    # readiness gate now runs once at the top of `download()` rather than
    # once per yt-dlp invocation, this must not trigger a second probe.
    monotonic_now = 0.0
    monkeypatch.setattr(cache.time, "monotonic", lambda: monotonic_now)

    audio_output = tmp_path / "audio.m4a"
    video_output = tmp_path / "video.mp4"
    audio_attempts = 0

    def fake_popen(command, **kwargs):
        nonlocal audio_attempts, monotonic_now
        output_template = command[command.index("-o") + 1]
        if "audio" in output_template:
            audio_attempts += 1
            if audio_attempts == 1:
                return FakePopen(
                    stderr_lines=[
                        "ERROR: HTTP Error 403: Forbidden while downloading fragment 1"
                    ],
                    returncode=1,
                )
            audio_output.write_bytes(b"audio")
        else:
            monotonic_now += cache.PO_TOKEN_PROVIDER_INFO_CACHE_TTL_SECONDS + 1.0
            video_output.write_bytes(b"video")
        return FakePopen()

    try:
        with patch(
            "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
            side_effect=fake_popen,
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
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(),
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
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        side_effect=FileNotFoundError(),
    ):
        with pytest.raises(RuntimeError, match="yt-dlp binary not found: missing-ytdlp"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["missing-ytdlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_reports_timeout(monkeypatch, tmp_path):
    monkeypatch.setattr(config.assets, "youtube_download_timeout_seconds", 5)
    monotonic_values = iter([0.0, 1000.0])
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client.monotonic",
        lambda: next(monotonic_values),
    )

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(),
    ):
        with pytest.raises(RuntimeError, match="yt-dlp download timed out"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_times_out_when_process_outlives_stdout_eof(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(config.assets, "youtube_download_timeout_seconds", 5)
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client.monotonic", lambda: 0.0
    )
    process = TimeoutThenExitPopen()

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=process,
    ):
        with pytest.raises(RuntimeError, match="yt-dlp download timed out"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert process.killed is True


def test_run_and_find_output_reports_stderr_on_failure(tmp_path):
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(stderr_lines=["download rejected"], returncode=1),
    ):
        with pytest.raises(RuntimeError, match="download rejected"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_keeps_reading_when_on_progress_raises(tmp_path, caplog):
    output = tmp_path / "download.mp4"
    output.write_bytes(b"video")
    process = FakePopen(
        stdout_lines=[
            f"{PROGRESS_LINE_PREFIX}10.0% 100 1000\n",
            f"{PROGRESS_LINE_PREFIX}50.0% 500 1000\n",
            f"{PROGRESS_LINE_PREFIX}90.0% 900 1000\n",
        ]
    )
    events: list[float] = []

    def flaky_on_progress(percent, stage):
        events.append(percent)
        raise RuntimeError("progress callback boom")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=process,
    ):
        with caplog.at_level("WARNING"):
            result = YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
                on_progress=flaky_on_progress,
            )

    assert result == output
    assert events == [10.0, 50.0, 90.0]
    assert process.killed is False
    assert process.stdout.closed is True
    assert process.stderr.closed is True
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1


def test_run_and_find_output_kills_process_when_stdout_stream_raises(tmp_path):
    class StdoutBroke(RuntimeError):
        pass

    process = FakePopen()
    process.stdout = BoomStream(
        [f"{PROGRESS_LINE_PREFIX}10.0% 100 1000\n"] * 3,
        boom_after=1,
        exc=StdoutBroke("stdout pipe broke"),
    )

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=process,
    ):
        with pytest.raises(StdoutBroke, match="stdout pipe broke"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert process.killed is True
    assert process.stdout.closed is True
    assert process.stderr.closed is True


def test_run_and_find_output_drops_progress_lines_when_queue_overflows(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_client._STDOUT_QUEUE_MAXSIZE", 10
    )
    progress_lines = [f"{PROGRESS_LINE_PREFIX}{i % 100}.0% {i} 10000\n" for i in range(200)]
    error_line = "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1"
    process = FakePopen(stdout_lines=[*progress_lines, error_line], returncode=1)

    callback_count = 0

    def slow_on_progress(percent, stage):
        nonlocal callback_count
        callback_count += 1
        time.sleep(0.005)

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=process,
    ):
        with pytest.raises(RuntimeError) as error:
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
                on_progress=slow_on_progress,
            )

    assert error.value.kind == YoutubeDownloadFailureKind.GVS_FORBIDDEN
    assert callback_count < 200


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


def test_run_and_find_output_requires_output_file(tmp_path):
    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(),
    ):
        with pytest.raises(RuntimeError, match="did not produce an output file"):
            YoutubeDlpDownloadClient()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_parses_progress_lines_and_ignores_others(tmp_path):
    events: list[tuple[float, str]] = []
    output = tmp_path / "download.mp4"
    output.write_bytes(b"video")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(
            stdout_lines=[
                "[download] Destination: download.mp4\n",
                f"{PROGRESS_LINE_PREFIX}45.2% 5242880 10485760\n",
            ]
        ),
    ):
        YoutubeDlpDownloadClient()._run_and_find_output(
            ["yt-dlp"],
            temp_dir=tmp_path,
            prefix="download",
            stage="video",
            on_progress=lambda percent, stage: events.append((percent, stage)),
        )

    assert events == [(45.2, "video")]


def test_run_and_find_output_falls_back_to_byte_ratio_when_percent_unknown(tmp_path):
    events: list[tuple[float, str]] = []
    output = tmp_path / "download.mp4"
    output.write_bytes(b"video")

    with patch(
        "fast_domain.assets.services.youtube_download_client.subprocess.Popen",
        return_value=FakePopen(
            stdout_lines=[f"{PROGRESS_LINE_PREFIX}NA% 2000 8000\n"]
        ),
    ):
        YoutubeDlpDownloadClient()._run_and_find_output(
            ["yt-dlp"],
            temp_dir=tmp_path,
            prefix="download",
            stage="video",
            on_progress=lambda percent, stage: events.append((percent, stage)),
        )

    assert events == [(25.0, "video")]
