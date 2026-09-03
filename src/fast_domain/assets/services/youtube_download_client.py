"""yt-dlp command construction and process execution.

`_run_and_find_output` bounds the memory it keeps for a run: the stdout queue
holds at most `_STDOUT_QUEUE_MAXSIZE` lines (progress lines are dropped,
best-effort, once it is full) and `stderr_lines` keeps only the most recent
`_STDERR_LINES_MAXLEN` lines.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from time import monotonic

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.proxy import redact_proxy_url
from fast_domain.egress.subprocess_env import build_subprocess_egress_env
from fast_domain.info.runtime_tools import collect_po_token_provider_info

logger = logging.getLogger(__name__)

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
_STDERR_LINES_MAXLEN = 2000


@dataclass
class YoutubeDownloadClientResult:
    """Absolute paths produced by a download client."""

    download_path: Path | None = None
    audio_path: Path | None = None
    video_path: Path | None = None
    format_selectors: dict[str, str] = field(default_factory=dict)


class YoutubeDownloadFailureKind(str, Enum):
    """Classifications for yt-dlp failures that affect retry handling."""

    RATE_LIMITED = "rate_limited"
    BOT_CHECK = "bot_check"
    GVS_FORBIDDEN = "gvs_forbidden"
    FORMAT_UNAVAILABLE = "format_unavailable"
    PERMANENT = "permanent"
    UNKNOWN = "unknown"


class YoutubeDownloadError(RuntimeError):
    """A sanitized yt-dlp error with a retry-relevant failure kind."""

    def __init__(self, message: str, *, kind: YoutubeDownloadFailureKind):
        super().__init__(message)
        self.kind = kind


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
        output_dir.mkdir(parents=True, exist_ok=True)
        cfg = fast_domain_config.assets
        if cfg.youtube_download_po_token_provider_enabled:
            _require_po_token_provider_ready()
        if mode == YoutubeDownloadMode.NORMAL:
            download_path, format_selector = self._run_single(
                youtube.youtube_url,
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
                youtube.youtube_url, temp_dir=output_dir, on_progress=on_progress
            )
            return YoutubeDownloadClientResult(
                audio_path=audio_path,
                format_selectors={"audio": format_selector},
            )
        if mode == YoutubeDownloadMode.VIDEO_ONLY:
            video_path, format_selector = self._run_single(
                youtube.youtube_url,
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
                youtube.youtube_url, temp_dir=output_dir, on_progress=on_progress
            )
            video_path, video_format_selector = self._run_single(
                youtube.youtube_url,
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
        youtube_url: str,
        *,
        temp_dir: Path,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> tuple[Path, str]:
        cfg = fast_domain_config.assets
        return self._run_with_fallback(
            youtube_url,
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
        youtube_url: str,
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
            youtube_url,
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
        youtube_url: str,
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
                youtube_url,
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
        youtube_url: str,
        *,
        format_selector: str,
        output_template: str,
        extra_args: list[str] | None = None,
    ) -> list[str]:
        cfg = fast_domain_config.assets
        command = [
            cfg.youtube_download_ytdlp_binary,
            "--no-playlist",
            "-f",
            format_selector,
            "-o",
            output_template,
            "--newline",
            "--progress",
            "--progress-template",
            PROGRESS_TEMPLATE_ARG,
        ]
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
        command.extend(extra_args or [])
        command.extend(["--", youtube_url])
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
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"yt-dlp binary not found: {cfg.youtube_download_ytdlp_binary}"
            ) from exc

        stdout_lines: list[str] = []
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
                    stdout_lines.append(line.rstrip("\n"))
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
            if process.poll() is None:
                process.kill()
                process.wait()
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
        for line in stream:
            if line.startswith(PROGRESS_LINE_PREFIX):
                try:
                    output_queue.put_nowait(line)
                except queue.Full:
                    pass
            else:
                output_queue.put(line)
    except Exception as exc:
        errors.append(exc)
    finally:
        output_queue.put(None)


def _drain_to_list(stream, sink: deque[str]) -> None:
    """Collect every line from `stream` into `sink`, in order."""
    try:
        for line in stream:
            sink.append(line)
    except Exception:
        logger.warning("Failed to read yt-dlp stderr", exc_info=True)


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


def classify_youtube_download_failure(value: str) -> YoutubeDownloadFailureKind:
    """Classify redacted, untruncated yt-dlp output for retry decisions."""
    normalized = value.casefold()
    if "http error 429" in normalized:
        return YoutubeDownloadFailureKind.RATE_LIMITED
    if "sign in to confirm you're not a bot" in normalized:
        return YoutubeDownloadFailureKind.BOT_CHECK
    if any(
        signal in normalized
        for signal in (
            "private video",
            "video unavailable",
            "this video has been removed",
            "members-only",
            "does not pass filter",
        )
    ):
        return YoutubeDownloadFailureKind.PERMANENT
    if "http error 403" in normalized and (
        "fragment" in normalized or "[download]" in normalized
    ):
        return YoutubeDownloadFailureKind.GVS_FORBIDDEN
    if (
        "requested format is not available" in normalized
        or "no video formats found" in normalized
    ):
        return YoutubeDownloadFailureKind.FORMAT_UNAVAILABLE
    return YoutubeDownloadFailureKind.UNKNOWN


def sanitize_download_error(value: object, *, max_length: int | None = 2048) -> str:
    """Normalize external tool errors before storing or returning them."""
    text = _redact_download_secrets(str(value or ""))
    chars: list[str] = []
    previous_space = False
    for char in text:
        if char in "\r\n\t" or char == " ":
            if not previous_space:
                chars.append(" ")
                previous_space = True
            continue
        if ord(char) < 32 or ord(char) == 127:
            continue
        chars.append(char)
        previous_space = False
        if max_length is not None and len(chars) >= max_length:
            break
    return "".join(chars).strip()


def _redact_download_secrets(value: str) -> str:
    """Remove credentials and provider tokens from external-tool diagnostics."""
    import re

    value = re.sub(
        r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/@]*:[^\s/@]*@[^\s]+",
        lambda match: redact_proxy_url(match.group(0)),
        value,
    )
    value = re.sub(
        r"""(?i)(?<![A-Za-z0-9_])"""
        r"""(po_?token|potoken|access_token|refresh_token|id_token|token|api_?key|key|authorization)"""
        r"""=([^\s&"']+)""",
        r"\1=***",
        value,
    )
    return re.sub(
        r'(?i)("(?:po_?token|potoken|access_token|refresh_token|id_token|token|api_?key|key|authorization)"'
        r'\s*:\s*")[^"]+',
        r"\1***",
        value,
    )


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
