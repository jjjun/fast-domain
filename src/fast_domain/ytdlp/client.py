"""yt-dlp command construction and process execution.

`_run_and_find_output` bounds the memory it keeps for a run: the stdout queue
holds at most `_STDOUT_QUEUE_MAXSIZE` lines (progress lines are dropped,
best-effort, once it is full), failure diagnostics keep at most
`_STDOUT_LINES_MAXLEN` non-progress stdout lines and `_STDERR_LINES_MAXLEN`
stderr lines, and each retained line is capped at `_OUTPUT_LINE_MAX_LENGTH`
characters.
"""

from __future__ import annotations

import logging
import queue
import re
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from time import monotonic

import psutil

from fast_domain.process_control import (
    ProcessIdentity,
    capture_process_identity,
    close_process_identity,
    get_subprocess_process_group_kwargs,
    kill_process_group,
)
from fast_domain.ytdlp.errors import (
    DownloadError,
    DownloadFailureKind,
    YtdlpConfigurationError,
    classify_download_failure,
    sanitize_download_error,
)
from fast_domain.ytdlp.settings import ProxySpec, YtdlpSettings
from fast_domain.ytdlp.video_id import canonical_youtube_url, is_valid_video_id

logger = logging.getLogger(__name__)
_PROXY_CREDENTIAL_WARNING_LOCK = threading.Lock()
_PROXY_CREDENTIAL_WARNING_EMITTED = False


def _warn_proxy_credentials_once() -> None:
    global _PROXY_CREDENTIAL_WARNING_EMITTED
    with _PROXY_CREDENTIAL_WARNING_LOCK:
        if _PROXY_CREDENTIAL_WARNING_EMITTED:
            return
        _PROXY_CREDENTIAL_WARNING_EMITTED = True
    logger.warning(
        "Configured assets proxy has credentials; ffmpeg-fetched HTTPS media may "
        "bypass the proxy."
    )

# Sentinel prefix for the yt-dlp `--progress-template` line, chosen so the
# parser does not depend on yt-dlp's human-readable progress layout.
PROGRESS_LINE_PREFIX = "__FAST_DOMAIN_YTDLP_PROGRESS__ "
PROGRESS_TEMPLATE_ARG = (
    "download:"
    + PROGRESS_LINE_PREFIX
    + "%(progress._percent_str)s %(progress.downloaded_bytes)s %(progress.total_bytes_estimate)s"
)

# Bounds for the in-memory buffers `_run_and_find_output` keeps for a single
# yt-dlp run (fast-domain#348).
_STDOUT_QUEUE_MAXSIZE = 1000
_STDOUT_LINES_MAXLEN = 1000
_STDERR_LINES_MAXLEN = 2000
_OUTPUT_LINE_MAX_LENGTH = 4096

# A comma-separated list of yt-dlp YouTube client names, e.g. "mweb" or "tv,web_safari".
_PLAYER_CLIENT_PATTERN = re.compile(r"[A-Za-z0-9_-]+(?:,[A-Za-z0-9_-]+)*")


class DownloadMode(str, Enum):
    """Which streams a download produces."""

    NORMAL = "normal"
    AUDIO_ONLY = "audio_only"
    VIDEO_ONLY = "video_only"
    SPLIT_AV = "split_av"


@dataclass
class DownloadResult:
    """Absolute paths produced by a download client."""

    download_path: Path | None = None
    audio_path: Path | None = None
    video_path: Path | None = None
    format_selectors: dict[str, str] = field(default_factory=dict)


class YtdlpClient:
    """Small wrapper around the yt-dlp executable.

    The caller supplies everything environmental: the settings, the resolved
    proxy and the child environment. The client reads no global configuration.
    """

    def __init__(
        self,
        settings: YtdlpSettings,
        *,
        proxy: ProxySpec | None,
        subprocess_env: Mapping[str, str],
    ):
        self._settings = settings
        self._proxy = proxy
        self._subprocess_env = dict(subprocess_env)

    def download(
        self,
        video_id: str,
        *,
        mode: DownloadMode,
        output_dir: Path,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> DownloadResult:
        if not is_valid_video_id(video_id):
            raise ValueError("A valid YouTube video ID is required for download")
        output_dir.mkdir(parents=True, exist_ok=True)
        settings = self._settings
        if mode == DownloadMode.NORMAL:
            download_path, format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="download",
                format_selector=settings.normal_format,
                fallback_format=settings.fallback_format,
                merge=True,
                stage="media",
                on_progress=on_progress,
            )
            return DownloadResult(
                download_path=download_path,
                format_selectors={"download": format_selector},
            )
        if mode == DownloadMode.AUDIO_ONLY:
            audio_path, format_selector = self._run_audio(
                video_id, temp_dir=output_dir, on_progress=on_progress
            )
            return DownloadResult(
                audio_path=audio_path,
                format_selectors={"audio": format_selector},
            )
        if mode == DownloadMode.VIDEO_ONLY:
            video_path, format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="video",
                format_selector=settings.video_format,
                merge=False,
                stage="video",
                on_progress=on_progress,
            )
            return DownloadResult(
                video_path=video_path,
                format_selectors={"video": format_selector},
            )
        if mode == DownloadMode.SPLIT_AV:
            audio_path, audio_format_selector = self._run_audio(
                video_id, temp_dir=output_dir, on_progress=on_progress
            )
            video_path, video_format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="video",
                format_selector=settings.video_format,
                merge=False,
                stage="video",
                on_progress=on_progress,
            )
            return DownloadResult(
                audio_path=audio_path,
                video_path=video_path,
                format_selectors={
                    "audio": audio_format_selector,
                    "video": video_format_selector,
                },
            )
        raise ValueError(f"Unsupported YouTube download mode: {mode}")

    def _run_audio(
        self,
        video_id: str,
        *,
        temp_dir: Path,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> tuple[Path, str]:
        settings = self._settings
        return self._run_with_fallback(
            video_id,
            temp_dir=temp_dir,
            prefix="audio",
            format_selector=settings.audio_format,
            fallback_format=settings.fallback_format,
            output_template=str(temp_dir / "audio.%(ext)s"),
            extra_args=["-x", "--audio-format", settings.audio_ext],
            stage="audio",
            on_progress=on_progress,
        )

    def _run_single(
        self,
        video_id: str,
        *,
        temp_dir: Path,
        prefix: str,
        format_selector: str,
        merge: bool,
        fallback_format: str | None = None,
        stage: str = "media",
        on_progress: Callable[[float, str], None] | None = None,
    ) -> tuple[Path, str]:
        settings = self._settings
        extra_args: list[str] = []
        if merge and settings.container:
            extra_args.extend(["--merge-output-format", settings.container])
        return self._run_with_fallback(
            video_id,
            temp_dir=temp_dir,
            prefix=prefix,
            format_selector=format_selector,
            fallback_format=fallback_format,
            output_template=str(temp_dir / f"{prefix}.%(ext)s"),
            extra_args=extra_args,
            stage=stage,
            on_progress=on_progress,
        )

    def _run_with_fallback(
        self,
        video_id: str,
        *,
        temp_dir: Path,
        prefix: str,
        format_selector: str,
        fallback_format: str | None = None,
        output_template: str,
        extra_args: list[str],
        stage: str = "media",
        on_progress: Callable[[float, str], None] | None = None,
    ) -> tuple[Path, str]:
        def run(selector: str) -> Path:
            command = self._build_ytdlp_command(
                video_id,
                format_selector=selector,
                output_template=output_template,
                extra_args=extra_args,
            )
            return self._run_and_find_output(
                command,
                temp_dir=temp_dir,
                prefix=prefix,
                stage=stage,
                on_progress=on_progress,
            )

        try:
            return run(format_selector), format_selector
        except DownloadError as exc:
            if (
                fallback_format is None
                or exc.kind
                not in {
                    DownloadFailureKind.GVS_FORBIDDEN,
                    DownloadFailureKind.FORMAT_UNAVAILABLE,
                }
            ):
                raise
            self._remove_output_artifacts(temp_dir, prefix=prefix)
            return run(fallback_format), fallback_format

    @staticmethod
    def _remove_output_artifacts(temp_dir: Path, *, prefix: str) -> None:
        for path in temp_dir.glob(f"{prefix}.*"):
            if path.is_file():
                path.unlink()

    def _build_ytdlp_command(
        self,
        video_id: str,
        *,
        format_selector: str,
        output_template: str,
        extra_args: list[str] | None = None,
    ) -> list[str]:
        if not is_valid_video_id(video_id):
            raise ValueError("A valid YouTube video ID is required for download")

        settings = self._settings
        command = [
            settings.ytdlp_binary,
            "--ignore-config",
            "--no-playlist",
            "--use-extractors",
            "youtube",
        ]
        proxy = self._proxy
        if proxy is not None and proxy.server is not None:
            if proxy.has_credentials:
                _warn_proxy_credentials_once()
            else:
                command.extend(["--proxy", proxy.server])
        command.extend(
            [
                "-f",
                format_selector,
                "-o",
                output_template,
                "--newline",
                "--progress",
                "--progress-template",
                PROGRESS_TEMPLATE_ARG,
            ]
        )
        command.extend(["--js-runtimes", settings.js_runtime])
        if settings.player_client is not None:
            if _PLAYER_CLIENT_PATTERN.fullmatch(settings.player_client) is None:
                # yt-dlp splits extractor arguments on ";" and "=", so anything
                # outside the client-name alphabet could smuggle in more arguments.
                raise YtdlpConfigurationError(
                    "assets.youtube_download_player_client must be a comma-separated "
                    "list of yt-dlp client names (letters, digits, '_' and '-')."
                )
            command.extend(
                ["--extractor-args", "youtube:player_client=" + settings.player_client]
            )
        if settings.po_token_provider_enabled:
            if settings.po_token_provider_base_url_has_userinfo:
                # The extractor argument is the only way to hand yt-dlp the base
                # URL, and the argv is visible to other local users.
                raise YtdlpConfigurationError(
                    "The PO Token provider base URL must not contain credentials; "
                    "yt-dlp would receive it on the command line."
                )
            command.extend(
                [
                    "--extractor-args",
                    "youtubepot-bgutilhttp:base_url="
                    + settings.po_token_provider_base_url,
                ]
            )
        max_size = settings.max_file_size_bytes
        if max_size is not None:
            command.extend(["--max-filesize", str(max_size)])
        max_duration = settings.max_duration_seconds
        if max_duration is not None:
            # `--break-match-filters` (rather than the non-breaking
            # `--match-filter`) is required here: a plain match-filter skip is
            # not an error, so yt-dlp would exit 0 with no output file and
            # `classify_download_failure` would never run, leaving the
            # row to retry forever instead of being disabled (fast-domain#349).
            command.extend(["--break-match-filters", f"duration < {max_duration}"])
        if not settings.allow_live_streams:
            command.extend(["--break-match-filters", "!is_live & !was_live"])
        command.extend(extra_args or [])
        command.extend(["--", canonical_youtube_url(video_id)])
        return command

    def _run_and_find_output(
        self,
        command: list[str],
        *,
        temp_dir: Path,
        prefix: str,
        stage: str = "media",
        on_progress: Callable[[float, str], None] | None = None,
    ) -> Path:
        settings = self._settings
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=self._subprocess_env,
                **get_subprocess_process_group_kwargs(),
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"yt-dlp binary not found: {settings.ytdlp_binary}"
            ) from exc
        process_identity = capture_process_identity(process)

        stdout_lines: deque[str] = deque(maxlen=_STDOUT_LINES_MAXLEN)
        stderr_lines: deque[str] = deque(maxlen=_STDERR_LINES_MAXLEN)
        stdout_queue: queue.Queue[str | None] = queue.Queue(maxsize=_STDOUT_QUEUE_MAXSIZE)
        stdout_errors: list[Exception] = []
        stdout_thread = threading.Thread(
            target=_drain_to_queue,
            args=(process.stdout, stdout_queue, stdout_errors),
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_drain_to_list, args=(process.stderr, stderr_lines), daemon=True
        )
        stdout_thread.start()
        stderr_thread.start()

        deadline = monotonic() + settings.timeout_seconds
        timed_out = False
        on_progress_error_logged = False
        returncode: int | None = None
        try:
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    line = stdout_queue.get(timeout=remaining)
                except queue.Empty:
                    timed_out = True
                    break
                if line is None:
                    break
                percent = _parse_progress_percent(line)
                if percent is None:
                    stdout_lines.append(_bounded_output_line(line.rstrip("\n")))
                elif on_progress is not None:
                    try:
                        on_progress(percent, stage)
                    except Exception:
                        if not on_progress_error_logged:
                            logger.warning(
                                "yt-dlp on_progress callback failed", exc_info=True
                            )
                            on_progress_error_logged = True

            if not stdout_errors and not timed_out:
                try:
                    returncode = process.wait(timeout=max(0.0, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            if timed_out or process.poll() is None:
                _kill_process_tree(process, process_identity)
            else:
                close_process_identity(process_identity)
            stdout_thread.join(timeout=1)
            stderr_thread.join(timeout=1)
            process.stdout.close()
            process.stderr.close()

        if stdout_errors:
            raise stdout_errors[0]

        if timed_out:
            raise RuntimeError("yt-dlp download timed out")

        if returncode != 0:
            stderr_output = "".join(stderr_lines)
            combined_stdout = "\n".join(stdout_lines)
            # `--break-match-filters` rejections are reported by yt-dlp on
            # stdout only (no stderr output), so fall back to stdout here too
            # or the stored error would just read "yt-dlp download failed".
            error_text = (
                sanitize_download_error(stderr_output or combined_stdout)
                or "yt-dlp download failed"
            )
            classified_output = sanitize_download_error(
                "\n".join(part for part in (stderr_output, combined_stdout) if part),
                max_length=None,
            )
            raise DownloadError(
                error_text,
                kind=classify_download_failure(classified_output),
            )

        candidates = [
            path
            for path in temp_dir.glob(f"{prefix}.*")
            if path.is_file()
            and not path.name.endswith((".part", ".ytdl", ".temp"))
            and not path.name.endswith(".json")
        ]
        if not candidates:
            raise RuntimeError("yt-dlp did not produce an output file")
        return max(candidates, key=lambda path: path.stat().st_size)


def _kill_process_tree(
    process: subprocess.Popen[str], process_identity: ProcessIdentity | None
) -> None:
    if process.pid is None:
        if process.poll() is None:
            process.kill()
        process.wait()
        return

    process_children = None
    if process_identity is not None:
        try:
            process_children = process_identity.process.children(recursive=True)
        except psutil.Error:
            pass

    try:
        kill_process_group(process, process_identity, process_children)
        process.wait()
        while process_children:
            _, process_children = psutil.wait_procs(process_children, timeout=1)
            for child in process_children:
                try:
                    child.kill()
                except psutil.Error:
                    pass
    finally:
        close_process_identity(process_identity)


def _drain_to_queue(
    stream, output_queue: "queue.Queue[str | None]", errors: list[Exception]
) -> None:
    """Forward each line from `stream` to `output_queue`, then a `None` sentinel.

    Progress lines are dropped (best-effort) once `output_queue` is full, so a
    slow `on_progress` consumer cannot stall yt-dlp's stdout pipe; every other
    line blocks so failure classification never loses stdout output. Any
    exception raised while reading `stream` is recorded in `errors` instead of
    being lost in this daemon thread, so the consumer can re-raise it.
    """
    try:
        for line in _iter_bounded_lines(stream):
            if line.startswith(PROGRESS_LINE_PREFIX):
                try:
                    output_queue.put_nowait(line)
                except queue.Full:
                    pass
            else:
                output_queue.put(_bounded_output_line(line))
    except Exception as exc:
        errors.append(exc)
    finally:
        output_queue.put(None)


def _drain_to_list(stream, sink: deque[str]) -> None:
    """Collect every line from `stream` into `sink`, in order."""
    try:
        for line in _iter_bounded_lines(stream):
            sink.append(_bounded_output_line(line))
    except Exception:
        logger.warning("Failed to read yt-dlp stderr", exc_info=True)


def _bounded_output_line(line: str) -> str:
    return line[:_OUTPUT_LINE_MAX_LENGTH]


def _iter_bounded_lines(stream):
    while line := stream.readline(_OUTPUT_LINE_MAX_LENGTH + 1):
        bounded_line = line[:_OUTPUT_LINE_MAX_LENGTH]
        while len(line) > _OUTPUT_LINE_MAX_LENGTH and not line.endswith("\n"):
            line = stream.readline(_OUTPUT_LINE_MAX_LENGTH + 1)
            if not line:
                break
        yield bounded_line


def _parse_progress_percent(line: str) -> float | None:
    """Parse a percent out of a `PROGRESS_TEMPLATE_ARG` line, or None if `line` isn't one."""
    if not line.startswith(PROGRESS_LINE_PREFIX):
        return None
    fields = line[len(PROGRESS_LINE_PREFIX) :].split()
    if not fields:
        return None
    try:
        return _clamp_percent(float(fields[0].rstrip("%")))
    except ValueError:
        pass
    if len(fields) >= 3:
        try:
            downloaded = float(fields[1])
            total = float(fields[2])
        except ValueError:
            return None
        if total > 0:
            return _clamp_percent(downloaded / total * 100)
    return None


def _clamp_percent(value: float) -> float:
    return max(0.0, min(100.0, value))
