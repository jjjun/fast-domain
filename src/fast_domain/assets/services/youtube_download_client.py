"""yt-dlp command construction and process execution."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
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
        if mode == YoutubeDownloadMode.NORMAL:
            return YoutubeDownloadClientResult(
                download_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="download",
                    format_selector=fast_domain_config.assets.youtube_download_normal_format,
                    merge=True,
                )
            )
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            return YoutubeDownloadClientResult(
                audio_path=self._run_audio(youtube.youtube_url, temp_dir=output_dir)
            )
        if mode == YoutubeDownloadMode.VIDEO_ONLY:
            return YoutubeDownloadClientResult(
                video_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="video",
                    format_selector=fast_domain_config.assets.youtube_download_video_format,
                    merge=False,
                )
            )
        if mode == YoutubeDownloadMode.SPLIT_AV:
            return YoutubeDownloadClientResult(
                audio_path=self._run_audio(youtube.youtube_url, temp_dir=output_dir),
                video_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="video",
                    format_selector=fast_domain_config.assets.youtube_download_video_format,
                    merge=False,
                ),
            )
        raise ValueError(f"Unsupported YouTube download mode: {mode}")

    def _run_audio(self, youtube_url: str, *, temp_dir: Path) -> Path:
        cfg = fast_domain_config.assets
        command = self._build_ytdlp_command(
            youtube_url,
            format_selector=cfg.youtube_download_audio_format,
            output_template=str(temp_dir / "audio.%(ext)s"),
            extra_args=["-x", "--audio-format", cfg.youtube_download_audio_ext],
        )
        return self._run_and_find_output(command, temp_dir=temp_dir, prefix="audio")

    def _run_single(
        self,
        youtube_url: str,
        *,
        temp_dir: Path,
        prefix: str,
        format_selector: str,
        merge: bool,
    ) -> Path:
        cfg = fast_domain_config.assets
        extra_args: list[str] = []
        if merge and cfg.youtube_download_container:
            extra_args.extend(["--merge-output-format", cfg.youtube_download_container])
        command = self._build_ytdlp_command(
            youtube_url,
            format_selector=format_selector,
            output_template=str(temp_dir / f"{prefix}.%(ext)s"),
            extra_args=extra_args,
        )
        return self._run_and_find_output(command, temp_dir=temp_dir, prefix=prefix)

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
            raise RuntimeError(sanitize_download_error(exc.stderr) or "yt-dlp download failed") from exc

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


def sanitize_download_error(value: object, *, max_length: int = 2048) -> str:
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
        if len(chars) >= max_length:
            break
    return "".join(chars).strip()


def _redact_download_secrets(value: str) -> str:
    """Remove credentials and provider tokens from external-tool diagnostics."""
    import re

    value = re.sub(
        r"https?://[^\s/@]+:[^\s/@]*@[^\s]+",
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
