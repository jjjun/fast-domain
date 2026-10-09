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
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

import psutil

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.assets.services.youtube_download_errors import (
    YoutubeDownloadError,
    YoutubeDownloadFailureKind,
    classify_youtube_download_failure,
    sanitize_download_error,
)
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import resolve_egress_proxy
from fast_domain.egress.subprocess_env import build_subprocess_egress_env
from fast_domain.info.runtime_tools import collect_po_token_provider_info
from fast_domain.invoke.subprocess_runner import (
    ProcessIdentity,
    capture_process_identity,
    close_process_identity,
    get_subprocess_process_group_kwargs,
    kill_process_group,
)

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


@dataclass
class YoutubeDownloadClientResult:
    """Absolute paths produced by a download client."""

    download_path: Path | None = None
    audio_path: Path | None = None
    video_path: Path | None = None
    format_selectors: dict[str, str] = field(default_factory=dict)


class YoutubeDlpDownloadClient:
    """Small wrapper around the yt-dlp executable."""

    def download(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        mode: YoutubeDownloadMode,
        output_dir: Path,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> YoutubeDownloadClientResult:
        video_id = youtube.video_id
        if not YoutubeStrategy.is_valid_video_id(video_id):
            raise ValueError("A valid YouTube video ID is required for download")
        output_dir.mkdir(parents=True, exist_ok=True)
        cfg = fast_domain_config.assets
        if cfg.youtube_download_po_token_provider_enabled:
            _require_po_token_provider_ready()
        if mode == YoutubeDownloadMode.NORMAL:
            download_path, format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="download",
                format_selector=cfg.youtube_download_normal_format,
                fallback_format=cfg.youtube_download_fallback_format,
                merge=True,
                stage="media",
                on_progress=on_progress,
            )
            return YoutubeDownloadClientResult(
                download_path=download_path,
                format_selectors={"download": format_selector},
            )
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            audio_path, format_selector = self._run_audio(
                video_id, temp_dir=output_dir, on_progress=on_progress
            )
            return YoutubeDownloadClientResult(
                audio_path=audio_path,
                format_selectors={"audio": format_selector},
            )
        if mode == YoutubeDownloadMode.VIDEO_ONLY:
            video_path, format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="video",
                format_selector=cfg.youtube_download_video_format,
                merge=False,
                stage="video",
                on_progress=on_progress,
            )
            return YoutubeDownloadClientResult(
                video_path=video_path,
                format_selectors={"video": format_selector},
            )
        if mode == YoutubeDownloadMode.SPLIT_AV:
            audio_path, audio_format_selector = self._run_audio(
                video_id, temp_dir=output_dir, on_progress=on_progress
            )
            video_path, video_format_selector = self._run_single(
                video_id,
                temp_dir=output_dir,
                prefix="video",
                format_selector=cfg.youtube_download_video_format,
                merge=False,
                stage="video",
                on_progress=on_progress,
            )
            return YoutubeDownloadClientResult(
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
        cfg = fast_domain_config.assets
        return self._run_with_fallback(
            video_id,
            temp_dir=temp_dir,
            prefix="audio",
            format_selector=cfg.youtube_download_audio_format,
            fallback_format=cfg.youtube_download_fallback_format,
            output_template=str(temp_dir / "audio.%(ext)s"),
            extra_args=["-x", "--audio-format", cfg.youtube_download_audio_ext],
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
        cfg = fast_domain_config.assets
        extra_args: list[str] = []
        if merge and cfg.youtube_download_container:
            extra_args.extend(["--merge-output-format", cfg.youtube_download_container])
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
        except YoutubeDownloadError as exc:
            if (
                fallback_format is None
                or exc.kind
                not in {
                    YoutubeDownloadFailureKind.GVS_FORBIDDEN,
                    YoutubeDownloadFailureKind.FORMAT_UNAVAILABLE,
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

    @staticmethod
    def _build_ytdlp_command(
        video_id: str,
        *,
        format_selector: str,
        output_template: str,
        extra_args: list[str] | None = None,
    ) -> list[str]:
        if not YoutubeStrategy.is_valid_video_id(video_id):
            raise ValueError("A valid YouTube video ID is required for download")

        cfg = fast_domain_config.assets
        command = [
            cfg.youtube_download_ytdlp_binary,
            "--ignore-config",
            "--no-playlist",
            "--use-extractors",
            "youtube",
        ]
        resolved_proxy = resolve_egress_proxy(resolve_profile(EGRESS_PROFILE_ASSETS))
        if resolved_proxy is not None:
            if resolved_proxy.username is None:
                command.extend(["--proxy", resolved_proxy.server])
            else:
                _warn_proxy_credentials_once()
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
        command.extend(["--js-runtimes", cfg.youtube_download_js_runtime])
        if cfg.youtube_download_po_token_provider_enabled:
            command.extend(
                [
                    "--extractor-args",
                    "youtube:player_client=mweb",
                    "--extractor-args",
                    "youtubepot-bgutilhttp:base_url="
                    + cfg.youtube_download_po_token_provider_base_url,
                ]
            )
        max_size = cfg.youtube_download_max_file_size_bytes
        if max_size is not None:
            command.extend(["--max-filesize", str(max_size)])
        max_duration = cfg.youtube_download_max_duration_seconds
        if max_duration is not None:
            # `--break-match-filters` (rather than the non-breaking
            # `--match-filter`) is required here: a plain match-filter skip is
            # not an error, so yt-dlp would exit 0 with no output file and
            # `classify_youtube_download_failure` would never run, leaving the
            # row to retry forever instead of being disabled (fast-domain#349).
            command.extend(["--break-match-filters", f"duration < {max_duration}"])
        if not cfg.youtube_download_allow_live_streams:
            command.extend(["--break-match-filters", "!is_live & !was_live"])
        command.extend(extra_args or [])
        command.extend(["--", YoutubeStrategy.canonical_youtube_url(video_id)])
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
        cfg = fast_domain_config.assets
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=build_subprocess_egress_env(EGRESS_PROFILE_ASSETS),
                **get_subprocess_process_group_kwargs(),
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"yt-dlp binary not found: {cfg.youtube_download_ytdlp_binary}"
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

        deadline = monotonic() + cfg.youtube_download_timeout_seconds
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
            raise YoutubeDownloadError(
                error_text,
                kind=classify_youtube_download_failure(classified_output),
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


def _require_po_token_provider_ready() -> None:
    tools = collect_po_token_provider_info()
    unavailable = [
        tool.name
        for tool in tools
        if tool.name.startswith("bgutil-ytdlp-pot-provider") and tool.status != "ok"
    ]
    if unavailable:
        raise RuntimeError(
            "PO Token support is enabled but unavailable: " + ", ".join(unavailable)
        )
