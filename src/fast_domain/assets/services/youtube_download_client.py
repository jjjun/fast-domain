"""yt-dlp command construction and process execution."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.proxy import redact_proxy_url
from fast_domain.egress.subprocess_env import build_subprocess_egress_env
from fast_domain.info.runtime_tools import collect_youtube_download_info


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
    ) -> YoutubeDownloadClientResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        cfg = fast_domain_config.assets
        if mode == YoutubeDownloadMode.NORMAL:
            download_path, format_selector = self._run_single(
                youtube.youtube_url,
                temp_dir=output_dir,
                prefix="download",
                format_selector=cfg.youtube_download_normal_format,
                fallback_format=cfg.youtube_download_fallback_format,
                merge=True,
            )
            return YoutubeDownloadClientResult(
                download_path=download_path,
                format_selectors={"download": format_selector},
            )
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            audio_path, format_selector = self._run_audio(
                youtube.youtube_url, temp_dir=output_dir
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
            )
            return YoutubeDownloadClientResult(
                video_path=video_path,
                format_selectors={"video": format_selector},
            )
        if mode == YoutubeDownloadMode.SPLIT_AV:
            audio_path, audio_format_selector = self._run_audio(
                youtube.youtube_url, temp_dir=output_dir
            )
            video_path, video_format_selector = self._run_single(
                youtube.youtube_url,
                temp_dir=output_dir,
                prefix="video",
                format_selector=cfg.youtube_download_video_format,
                merge=False,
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

    def _run_audio(self, youtube_url: str, *, temp_dir: Path) -> tuple[Path, str]:
        cfg = fast_domain_config.assets
        return self._run_with_fallback(
            youtube_url,
            temp_dir=temp_dir,
            prefix="audio",
            format_selector=cfg.youtube_download_audio_format,
            fallback_format=cfg.youtube_download_fallback_format,
            output_template=str(temp_dir / "audio.%(ext)s"),
            extra_args=["-x", "--audio-format", cfg.youtube_download_audio_ext],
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
    ) -> tuple[Path, str]:
        def run(selector: str) -> Path:
            command = self._build_ytdlp_command(
                youtube_url,
                format_selector=selector,
                output_template=output_template,
                extra_args=extra_args,
            )
            return self._run_and_find_output(command, temp_dir=temp_dir, prefix=prefix)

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
        ]
        command.extend(["--js-runtimes", cfg.youtube_download_js_runtime])
        if cfg.youtube_download_po_token_provider_enabled:
            _require_po_token_provider_ready()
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
        command.extend(extra_args or [])
        command.extend(["--", youtube_url])
        return command

    def _run_and_find_output(
        self,
        command: list[str],
        *,
        temp_dir: Path,
        prefix: str,
    ) -> Path:
        cfg = fast_domain_config.assets
        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=cfg.youtube_download_timeout_seconds,
                env=build_subprocess_egress_env(EGRESS_PROFILE_ASSETS),
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"yt-dlp binary not found: {cfg.youtube_download_ytdlp_binary}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("yt-dlp download timed out") from exc
        except subprocess.CalledProcessError as exc:
            error_text = sanitize_download_error(exc.stderr) or "yt-dlp download failed"
            classified_output = sanitize_download_error(
                "\n".join(part for part in (exc.stderr, exc.stdout) if part),
                max_length=None,
            )
            raise YoutubeDownloadError(
                error_text,
                kind=classify_youtube_download_failure(classified_output),
            ) from exc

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
        r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/@]+:[^\s/@]*@[^\s]+",
        lambda match: redact_proxy_url(match.group(0)),
        value,
    )
    value = re.sub(
        r"(?i)\b(po_?token|potoken|token)=([^\s&]+)", r"\1=***", value
    )
    return re.sub(r'(?i)("(?:po_?token|potoken|token)"\s*:\s*")[^"]+', r"\1***", value)


def _require_po_token_provider_ready() -> None:
    info = collect_youtube_download_info()
    unavailable = [
        tool.name
        for tool in info.tools
        if tool.name.startswith("bgutil-ytdlp-pot-provider") and tool.status != "ok"
    ]
    if unavailable:
        raise RuntimeError(
            "PO Token support is enabled but unavailable: " + ", ".join(unavailable)
        )
