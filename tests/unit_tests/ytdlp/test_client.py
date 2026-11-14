from __future__ import annotations

import os
import time
from unittest.mock import Mock, patch

import pytest

from fast_domain.ytdlp import client as ytdlp_client
from fast_domain.ytdlp.client import (
    PROGRESS_LINE_PREFIX,
    PROGRESS_TEMPLATE_ARG,
    DownloadMode,
)
from fast_domain.ytdlp.errors import DownloadFailureKind, YtdlpConfigurationError
from fast_domain.ytdlp.settings import ProxySpec, YtdlpSettings
from tests.support.ytdlp import (
    BoomStream,
    FakePopen,
    TimeoutThenExitPopen,
    make_client,
)

POPEN = "fast_domain.ytdlp.client.subprocess.Popen"


def test_run_audio_builds_expected_ytdlp_command(tmp_path):
    settings = YtdlpSettings(
        ytdlp_binary="yt-dlp-test",
        audio_format="bestaudio",
        audio_ext="m4a",
        js_runtime="node-test",
        max_file_size_bytes=None,
    )
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert command == [
            "yt-dlp-test",
            "--ignore-config",
            "--no-playlist",
            "--use-extractors",
            "youtube",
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
            "--break-match-filters",
            "duration < 14400",
            "--break-match-filters",
            "!is_live & !was_live",
            "-x",
            "--audio-format",
            "m4a",
            "--",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        result = make_client(settings)._run_audio(
            "dQw4w9WgXcQ",
            temp_dir=tmp_path,
        )

    assert result == (output, "bestaudio")


def test_run_single_adds_merge_output_format_when_enabled(tmp_path):
    settings = YtdlpSettings(
        ytdlp_binary="yt-dlp-test",
        container="mp4",
        js_runtime="node-test",
        max_file_size_bytes=None,
    )
    output = tmp_path / "download.mp4"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"video")
        assert command == [
            "yt-dlp-test",
            "--ignore-config",
            "--no-playlist",
            "--use-extractors",
            "youtube",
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
            "--break-match-filters",
            "duration < 14400",
            "--break-match-filters",
            "!is_live & !was_live",
            "--merge-output-format",
            "mp4",
            "--",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        ]
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        result = make_client(settings)._run_single(
            "dQw4w9WgXcQ",
            temp_dir=tmp_path,
            prefix="download",
            format_selector="bestvideo+bestaudio",
            merge=True,
        )

    assert result == (output, "bestvideo+bestaudio")


def test_run_audio_retries_gvs_failure_with_configured_fallback(tmp_path):
    settings = YtdlpSettings(
        audio_format="bestaudio/best",
        fallback_format="best[height<=360][ext=mp4]/bestaudio/best",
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

    with patch(POPEN, side_effect=fake_popen):
        result = make_client(settings)._run_audio(
            "dQw4w9WgXcQ",
            temp_dir=tmp_path,
        )

    assert attempts == [
        "bestaudio/best",
        "best[height<=360][ext=mp4]/bestaudio/best",
    ]
    assert result == (output, "best[height<=360][ext=mp4]/bestaudio/best")


def test_run_audio_fallback_discards_failed_attempt_artifacts(tmp_path):
    settings = YtdlpSettings(
        audio_format="bestaudio/best",
        fallback_format="best[height<=360][ext=mp4]/bestaudio/best",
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

    with patch(POPEN, side_effect=fake_popen):
        result = make_client(settings)._run_audio(
            "dQw4w9WgXcQ",
            temp_dir=tmp_path,
        )

    assert result == (fallback_output, "best[height<=360][ext=mp4]/bestaudio/best")
    assert not failed_output.exists()


def test_download_returns_used_format_selectors(tmp_path):
    settings = YtdlpSettings(
        audio_format="bestaudio/best",
        fallback_format="best[height<=360][ext=mp4]/bestaudio/best",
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

    with patch(POPEN, side_effect=fake_popen):
        result = make_client(settings).download(
            "dQw4w9WgXcQ",
            mode=DownloadMode.AUDIO_ONLY,
            output_dir=tmp_path,
        )

    assert result.audio_path == output
    assert result.format_selectors == {
        "audio": "best[height<=360][ext=mp4]/bestaudio/best"
    }


def test_download_uses_canonical_url_from_video_id(tmp_path):
    settings = YtdlpSettings(audio_format="bestaudio")
    output = tmp_path / "audio.m4a"
    captured_commands = []

    def fake_popen(command, **kwargs):
        captured_commands.append(command)
        output.write_bytes(b"audio")
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        make_client(settings).download(
            "dQw4w9WgXcQ",
            mode=DownloadMode.AUDIO_ONLY,
            output_dir=tmp_path,
        )

    command = captured_commands[0]
    assert command[-1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert command[command.index("--use-extractors") + 1] == "youtube"


def test_download_rejects_invalid_video_id_before_spawning(monkeypatch, tmp_path):
    popen = Mock()
    monkeypatch.setattr(POPEN, popen)

    with pytest.raises(ValueError, match="valid YouTube video ID"):
        make_client().download(
            "invalid",
            mode=DownloadMode.AUDIO_ONLY,
            output_dir=tmp_path,
        )

    popen.assert_not_called()


def test_download_invokes_on_progress_with_stage_per_mode(tmp_path):
    settings = YtdlpSettings(audio_format="bestaudio", video_format="bestvideo")
    events: list[tuple[float, str]] = []

    def fake_popen(command, **kwargs):
        output_template = command[command.index("-o") + 1]
        if "audio" in output_template:
            (tmp_path / "audio.m4a").write_bytes(b"audio")
        else:
            (tmp_path / "video.mp4").write_bytes(b"video")
        return FakePopen(stdout_lines=[f"{PROGRESS_LINE_PREFIX}50.0% 500 1000\n"])

    with patch(POPEN, side_effect=fake_popen):
        make_client(settings).download(
            "dQw4w9WgXcQ",
            mode=DownloadMode.SPLIT_AV,
            output_dir=tmp_path,
            on_progress=lambda percent, stage: events.append((percent, stage)),
        )

    assert events == [(50.0, "audio"), (50.0, "video")]


def test_run_audio_does_not_retry_gvs_failure_without_fallback(tmp_path):
    settings = YtdlpSettings(fallback_format=None)
    popen = Mock(
        return_value=FakePopen(
            stderr_lines=[
                "ERROR: HTTP Error 403: Forbidden while downloading fragment 1"
            ],
            returncode=1,
        )
    )

    with patch(POPEN, popen):
        with pytest.raises(RuntimeError, match="HTTP Error 403"):
            make_client(settings)._run_audio(
                "dQw4w9WgXcQ",
                temp_dir=tmp_path,
            )

    assert popen.call_count == 1


def test_run_and_find_output_classifies_untruncated_combined_output(tmp_path):
    stderr = "progress " + ("x" * 3000)
    stdout = "[download] fragment 1 failed with HTTP Error 403: Forbidden"
    with patch(
        POPEN,
        return_value=FakePopen(
            stdout_lines=[stdout], stderr_lines=[stderr], returncode=1
        ),
    ):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == DownloadFailureKind.GVS_FORBIDDEN


def test_run_and_find_output_bounds_non_progress_stdout_lines(monkeypatch, tmp_path):
    monkeypatch.setattr(ytdlp_client, "_STDOUT_LINES_MAXLEN", 2)
    lines = ["old diagnostic", "middle diagnostic", "latest diagnostic"]
    with patch(POPEN, return_value=FakePopen(stdout_lines=lines, returncode=1)):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert "old diagnostic" not in str(error.value)
    assert "middle diagnostic" in str(error.value)
    assert "latest diagnostic" in str(error.value)


def test_run_and_find_output_truncates_stored_stdout_lines(monkeypatch, tmp_path):
    monkeypatch.setattr(ytdlp_client, "_OUTPUT_LINE_MAX_LENGTH", 32)
    line = "diagnostic: " + "x" * 1000
    with patch(POPEN, return_value=FakePopen(stdout_lines=[line], returncode=1)):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert str(error.value) == line[:32]


def test_run_and_find_output_excludes_progress_lines_from_failure_classification(
    tmp_path,
):
    progress_line = f"{PROGRESS_LINE_PREFIX}10.0% 100 1000\n"
    stdout_error_line = "[download] fragment 1 failed with HTTP Error 403: Forbidden"

    with patch(
        POPEN,
        return_value=FakePopen(
            stdout_lines=[progress_line, stdout_error_line],
            returncode=1,
        ),
    ):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == DownloadFailureKind.GVS_FORBIDDEN


def test_run_and_find_output_classifies_match_filter_rejection_as_permanent(tmp_path):
    # `--break-match-filters` rejections are reported by yt-dlp only on
    # stdout, with an empty stderr and a non-zero exit code.
    stdout_lines = [
        "[info] Some Title does not pass filter (duration < 600), skipping ..",
        "Aborting remaining downloads",
    ]
    with patch(
        POPEN, return_value=FakePopen(stdout_lines=stdout_lines, returncode=101)
    ):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert error.value.kind == DownloadFailureKind.PERMANENT
    assert "does not pass filter" in str(error.value)


def _build_command(settings: YtdlpSettings | None = None, **kwargs) -> list[str]:
    return make_client(settings)._build_ytdlp_command(
        "dQw4w9WgXcQ",
        format_selector="best",
        output_template="download.%(ext)s",
        **kwargs,
    )


def test_build_ytdlp_command_terminates_options_and_applies_max_filesize():
    command = make_client(
        YtdlpSettings(ytdlp_binary="yt-dlp", max_file_size_bytes=1234)
    )._build_ytdlp_command(
        "abc123xyz00",
        format_selector="best",
        output_template="download.%(ext)s",
        extra_args=["--merge-output-format", "mp4"],
    )

    assert "--max-filesize" in command
    assert command[command.index("--max-filesize") + 1] == "1234"
    assert command[-2:] == ["--", "https://www.youtube.com/watch?v=abc123xyz00"]


def test_build_ytdlp_command_uses_explicit_node_path():
    command = _build_command(YtdlpSettings(js_runtime="node:/opt/node/bin/node"))

    assert command[command.index("--js-runtimes") + 1] == "node:/opt/node/bin/node"


def test_build_ytdlp_command_applies_default_max_filesize():
    command = _build_command()

    assert command[command.index("--max-filesize") + 1] == "4294967296"


def test_build_ytdlp_command_omits_max_filesize_when_explicitly_none():
    command = _build_command(YtdlpSettings(max_file_size_bytes=None))

    assert "--max-filesize" not in command


def test_build_ytdlp_command_adds_break_match_filters_for_max_duration():
    command = _build_command(YtdlpSettings(max_duration_seconds=600))

    assert command[command.index("--break-match-filters") + 1] == "duration < 600"


def test_build_ytdlp_command_applies_default_duration_and_live_filters():
    command = _build_command()

    assert command[command.index("--break-match-filters") + 1] == "duration < 14400"
    assert "!is_live & !was_live" in command


def test_build_ytdlp_command_allows_live_streams_when_explicitly_enabled():
    command = _build_command(YtdlpSettings(allow_live_streams=True))

    assert "!is_live & !was_live" not in command


def test_build_ytdlp_command_omits_duration_filter_when_explicitly_none():
    command = _build_command(YtdlpSettings(max_duration_seconds=None))

    assert "duration <" not in command
    assert "!is_live & !was_live" in command


def test_build_ytdlp_command_adds_po_token_provider_arguments():
    command = _build_command(
        YtdlpSettings(
            po_token_provider_enabled=True,
            po_token_provider_base_url="http://127.0.0.1:5516",
        )
    )

    assert "youtubepot-bgutilhttp:base_url=http://127.0.0.1:5516" in command


def test_build_ytdlp_command_passes_the_default_po_token_provider_base_url_unchanged():
    command = _build_command(YtdlpSettings(po_token_provider_enabled=True))

    start = command.index("youtubepot-bgutilhttp:base_url=http://127.0.0.1:4416") - 1
    assert command[start : start + 2] == [
        "--extractor-args",
        "youtubepot-bgutilhttp:base_url=http://127.0.0.1:4416",
    ]


@pytest.mark.parametrize("po_token_provider_enabled", [True, False])
def test_build_ytdlp_command_leaves_the_player_client_to_ytdlp_by_default(
    po_token_provider_enabled,
):
    command = _build_command(
        YtdlpSettings(po_token_provider_enabled=po_token_provider_enabled)
    )

    assert not any("player_client" in argument for argument in command)


@pytest.mark.parametrize("player_client", ["mweb", "tv,web_safari", "web-safari_1"])
@pytest.mark.parametrize("po_token_provider_enabled", [True, False])
def test_build_ytdlp_command_passes_a_configured_player_client(
    player_client, po_token_provider_enabled
):
    command = _build_command(
        YtdlpSettings(
            player_client=player_client,
            po_token_provider_enabled=po_token_provider_enabled,
        )
    )

    index = command.index(f"youtube:player_client={player_client}")
    assert command[index - 1] == "--extractor-args"
    assert command.count(f"youtube:player_client={player_client}") == 1
    provider_arguments = [
        argument for argument in command if argument.startswith("youtubepot-")
    ]
    assert bool(provider_arguments) is po_token_provider_enabled


@pytest.mark.parametrize(
    "player_client", ["", " ", "mweb;x=y", "a b", "tv:1", "mweb,", ",mweb", "a=b", "tv\n"]
)
def test_build_ytdlp_command_rejects_an_invalid_player_client(player_client):
    settings = YtdlpSettings(player_client=player_client)

    with pytest.raises(YtdlpConfigurationError) as error:
        _build_command(settings)

    assert "youtube_download_player_client" in str(error.value)


def test_download_rejects_an_invalid_player_client_before_starting_ytdlp(tmp_path):
    client = make_client(YtdlpSettings(player_client="mweb;x=y"))

    with patch(POPEN) as popen:
        with pytest.raises(YtdlpConfigurationError):
            client.download(
                "dQw4w9WgXcQ", mode=DownloadMode.AUDIO_ONLY, output_dir=tmp_path
            )

    popen.assert_not_called()


@pytest.mark.parametrize(
    "base_url",
    [
        "http://user:secret@127.0.0.1:4416",
        "https://secret@pot.internal:4416",
        "http://:secret@127.0.0.1:4416/",
        "user:secret@127.0.0.1:4416",
    ],
)
def test_build_ytdlp_command_rejects_a_po_token_provider_base_url_with_userinfo(
    base_url,
):
    settings = YtdlpSettings(
        po_token_provider_enabled=True, po_token_provider_base_url=base_url
    )

    with pytest.raises(YtdlpConfigurationError) as error:
        _build_command(settings)

    assert "secret" not in str(error.value)
    assert "@" not in str(error.value)


def test_download_rejects_po_token_provider_userinfo_before_starting_ytdlp(tmp_path):
    client = make_client(
        YtdlpSettings(
            po_token_provider_enabled=True,
            po_token_provider_base_url="http://user:secret@127.0.0.1:4416",
        )
    )

    with patch(POPEN) as popen:
        with pytest.raises(YtdlpConfigurationError):
            client.download(
                "dQw4w9WgXcQ", mode=DownloadMode.AUDIO_ONLY, output_dir=tmp_path
            )

    popen.assert_not_called()


def test_build_ytdlp_command_ignores_the_base_url_while_the_provider_is_disabled():
    command = _build_command(
        YtdlpSettings(po_token_provider_base_url="http://user:secret@127.0.0.1:4416")
    )

    assert not any("secret" in argument or "@" in argument for argument in command)


def test_build_ytdlp_command_omits_po_token_provider_arguments_by_default():
    command = _build_command()

    assert not any(argument.startswith("youtubepot-") for argument in command)


def test_run_audio_passes_unauthenticated_assets_proxy_to_ytdlp_and_environment(
    tmp_path,
):
    proxy_url = "http://127.0.0.1:8888"
    subprocess_env = {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
    }
    client = make_client(
        proxy=ProxySpec(server=proxy_url), subprocess_env=subprocess_env
    )
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert command[command.index("--proxy") + 1] == proxy_url
        assert kwargs["env"] == subprocess_env
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        result = client._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)

    assert result == (output, "bestaudio/best")


def test_run_audio_omits_credentialed_proxy_from_argv_and_ignores_user_config(
    monkeypatch, tmp_path, caplog
):
    monkeypatch.setattr(ytdlp_client, "_PROXY_CREDENTIAL_WARNING_EMITTED", False)
    subprocess_env = {"HTTPS_PROXY": "http://user:secret@127.0.0.1:8888"}
    client = make_client(
        proxy=ProxySpec(server="http://127.0.0.1:8888", has_credentials=True),
        subprocess_env=subprocess_env,
    )
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert "--proxy" not in command
        assert all("user" not in argument for argument in command)
        assert all("secret" not in argument for argument in command)
        assert "--ignore-config" in command
        assert kwargs["env"]["HTTPS_PROXY"] == "http://user:secret@127.0.0.1:8888"
        assert "NO_PROXY" not in kwargs["env"]
        assert "no_proxy" not in kwargs["env"]
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        result = client._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)
        client._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)

    assert result == (output, "bestaudio/best")
    assert "secret" not in caplog.text
    assert (
        sum(
            "ffmpeg-fetched HTTPS media may bypass the proxy" in record.getMessage()
            for record in caplog.records
        )
        == 1
    )


def test_run_audio_without_a_proxy_passes_no_proxy_argument(tmp_path):
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert "--proxy" not in command
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        make_client(proxy=None)._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)


def test_client_snapshots_the_subprocess_environment(tmp_path):
    subprocess_env = {"PATH": "/usr/bin"}
    client = make_client(subprocess_env=subprocess_env)
    subprocess_env["PATH"] = "/changed"
    output = tmp_path / "audio.m4a"
    captured_env = {}

    def fake_popen(command, **kwargs):
        captured_env.update(kwargs["env"])
        output.write_bytes(b"audio")
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        client._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)

    assert captured_env == {"PATH": "/usr/bin"}


def test_run_and_find_output_ignores_partial_and_metadata_files(tmp_path):
    client = make_client()
    (tmp_path / "download.part").write_bytes(b"partial" * 10)
    (tmp_path / "download.json").write_bytes(b"metadata" * 10)
    small = tmp_path / "download.webm"
    large = tmp_path / "download.mp4"
    small.write_bytes(b"small")
    large.write_bytes(b"large-output")

    with patch(POPEN, return_value=FakePopen()):
        result = client._run_and_find_output(
            ["yt-dlp", "https://example.com/watch?v=1"],
            temp_dir=tmp_path,
            prefix="download",
        )

    assert result == large


def test_run_and_find_output_reports_missing_binary(tmp_path):
    settings = YtdlpSettings(ytdlp_binary="missing-ytdlp")

    with patch(POPEN, side_effect=FileNotFoundError()):
        with pytest.raises(
            RuntimeError, match="yt-dlp binary not found: missing-ytdlp"
        ):
            make_client(settings)._run_and_find_output(
                ["missing-ytdlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_reports_timeout(monkeypatch, tmp_path):
    settings = YtdlpSettings(timeout_seconds=5)
    monotonic_values = iter([0.0, 1000.0])
    monkeypatch.setattr(
        "fast_domain.ytdlp.client.monotonic",
        lambda: next(monotonic_values),
    )

    with patch(POPEN, return_value=FakePopen()):
        with pytest.raises(RuntimeError, match="yt-dlp download timed out"):
            make_client(settings)._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_times_out_when_process_outlives_stdout_eof(
    monkeypatch, tmp_path
):
    settings = YtdlpSettings(timeout_seconds=5)
    monkeypatch.setattr("fast_domain.ytdlp.client.monotonic", lambda: 0.0)
    process = TimeoutThenExitPopen()

    def kill_process_tree(child, _identity):
        child.kill()
        child.wait()

    kill_tree = Mock(side_effect=kill_process_tree)
    monkeypatch.setattr(ytdlp_client, "_kill_process_tree", kill_tree)

    with patch(POPEN, return_value=process):
        with pytest.raises(RuntimeError, match="yt-dlp download timed out"):
            make_client(settings)._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )

    assert process.killed is True
    kill_tree.assert_called_once()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups use new sessions")
def test_run_and_find_output_starts_new_session(tmp_path):
    settings = YtdlpSettings(audio_format="bestaudio")
    output = tmp_path / "audio.m4a"
    popen_kwargs = {}

    def fake_popen(command, **kwargs):
        popen_kwargs.update(kwargs)
        output.write_bytes(b"audio")
        return FakePopen()

    with patch(POPEN, side_effect=fake_popen):
        make_client(settings)._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)

    assert popen_kwargs["start_new_session"] is True


def test_run_and_find_output_reports_stderr_on_failure(tmp_path):
    with patch(
        POPEN,
        return_value=FakePopen(stderr_lines=["download rejected"], returncode=1),
    ):
        with pytest.raises(RuntimeError, match="download rejected"):
            make_client()._run_and_find_output(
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

    with patch(POPEN, return_value=process):
        with caplog.at_level("WARNING"):
            result = make_client()._run_and_find_output(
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

    with patch(POPEN, return_value=process):
        with pytest.raises(StdoutBroke, match="stdout pipe broke"):
            make_client()._run_and_find_output(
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
    monkeypatch.setattr(ytdlp_client, "_STDOUT_QUEUE_MAXSIZE", 10)
    progress_lines = [
        f"{PROGRESS_LINE_PREFIX}{i % 100}.0% {i} 10000\n" for i in range(200)
    ]
    error_line = (
        "[download] Got error: HTTP Error 403: Forbidden while downloading fragment 1"
    )
    process = FakePopen(stdout_lines=[*progress_lines, error_line], returncode=1)

    callback_count = 0

    def slow_on_progress(percent, stage):
        nonlocal callback_count
        callback_count += 1
        time.sleep(0.005)

    with patch(POPEN, return_value=process):
        with pytest.raises(RuntimeError) as error:
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
                on_progress=slow_on_progress,
            )

    assert error.value.kind == DownloadFailureKind.GVS_FORBIDDEN
    assert callback_count < 200


def test_run_and_find_output_requires_output_file(tmp_path):
    with patch(POPEN, return_value=FakePopen()):
        with pytest.raises(RuntimeError, match="did not produce an output file"):
            make_client()._run_and_find_output(
                ["yt-dlp"],
                temp_dir=tmp_path,
                prefix="download",
            )


def test_run_and_find_output_parses_progress_lines_and_ignores_others(tmp_path):
    events: list[tuple[float, str]] = []
    output = tmp_path / "download.mp4"
    output.write_bytes(b"video")

    with patch(
        POPEN,
        return_value=FakePopen(
            stdout_lines=[
                "[download] Destination: download.mp4\n",
                f"{PROGRESS_LINE_PREFIX}45.2% 5242880 10485760\n",
            ]
        ),
    ):
        make_client()._run_and_find_output(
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
        POPEN,
        return_value=FakePopen(stdout_lines=[f"{PROGRESS_LINE_PREFIX}NA% 2000 8000\n"]),
    ):
        make_client()._run_and_find_output(
            ["yt-dlp"],
            temp_dir=tmp_path,
            prefix="download",
            stage="video",
            on_progress=lambda percent, stage: events.append((percent, stage)),
        )

    assert events == [(25.0, "video")]
