"""Immutable inputs for the yt-dlp execution layer.

The defaults mirror `AssetConfig.youtube_download_*`;
`tests/unit_tests/assets/test_ytdlp_runtime.py` fails if the two drift apart.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# An optional scheme, then authority characters up to an "@": the URL carries userinfo.
# A scheme-less `user:secret@host` counts too, since the value reaches the argv unparsed.
_URL_USERINFO_PATTERN = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*://)?[^/?#]*@")


@dataclass(frozen=True)
class YtdlpSettings:
    """Everything `YtdlpClient` and the probes need, resolved by the caller."""

    ytdlp_binary: str = "yt-dlp"
    js_runtime: str = "node"
    po_token_provider_enabled: bool = False
    # May carry credentials, so it stays out of `repr()`.
    po_token_provider_base_url: str = field(default="http://127.0.0.1:4416", repr=False)
    po_token_provider_version: str = "1.3.2"
    # Unset lets yt-dlp choose its own YouTube clients.
    player_client: str | None = None
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    timeout_seconds: int = 60 * 30
    max_file_size_bytes: int | None = 4 * 1024**3
    max_duration_seconds: int | None = 4 * 60 * 60
    allow_live_streams: bool = False
    normal_format: str = "bv*+ba/b"
    audio_format: str = "bestaudio/best"
    video_format: str = "bestvideo/best"
    fallback_format: str | None = None
    audio_ext: str = "m4a"
    container: str | None = "mp4"

    @property
    def po_token_provider_base_url_has_userinfo(self) -> bool:
        """Whether the provider base URL carries credentials.

        yt-dlp receives the base URL only as a command-line extractor argument,
        so a URL with userinfo is rejected rather than passed on.
        """
        return _URL_USERINFO_PATTERN.match(self.po_token_provider_base_url) is not None


@dataclass(frozen=True)
class ProxySpec:
    """The egress proxy for a yt-dlp run, already validated by the caller.

    `server` never carries credentials. A credentialed proxy is reachable only
    through the child environment (`subprocess_env`), so it never appears in
    the yt-dlp argv.
    """

    server: str | None
    has_credentials: bool = False
