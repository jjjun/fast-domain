"""yt-dlp execution layer: subprocess client, error classifier and tool probes.

Infrastructure, not a feature: there is no feature declaration and no config
toggle. The package takes its inputs as arguments and must not import
`fast_domain.config`, `fast_domain.egress`, `fast_domain.info`,
`fast_domain.invoke`, the asset models, SQLAlchemy or FastAPI
(`tests/unit_tests/ytdlp/test_import_boundary.py` enforces this).
See `docs/guides/ytdlp/README.md`.
"""

from fast_domain.ytdlp.client import (
    DownloadMode,
    DownloadResult,
    YtdlpClient,
)
from fast_domain.ytdlp.errors import (
    DownloadError,
    DownloadFailureKind,
    YtdlpConfigurationError,
    classify_download_failure,
    sanitize_download_error,
)
from fast_domain.ytdlp.probe import (
    FFMPEG_MINIMUM_VERSION,
    NODE_MINIMUM_VERSION,
    YT_DLP_STALE_VERSION_DAYS,
    ToolStatus,
    probe_ffprobe,
    probe_po_token_provider,
    probe_tool,
    probe_youtube_tools,
    yt_dlp_version_age_days,
)
from fast_domain.ytdlp.settings import ProxySpec, YtdlpSettings
from fast_domain.ytdlp.video_id import (
    canonical_youtube_url,
    extract_video_id,
    is_valid_video_id,
)

__all__ = [
    "DownloadError",
    "DownloadFailureKind",
    "DownloadMode",
    "DownloadResult",
    "FFMPEG_MINIMUM_VERSION",
    "NODE_MINIMUM_VERSION",
    "ProxySpec",
    "ToolStatus",
    "YT_DLP_STALE_VERSION_DAYS",
    "YtdlpClient",
    "YtdlpConfigurationError",
    "YtdlpSettings",
    "canonical_youtube_url",
    "classify_download_failure",
    "extract_video_id",
    "is_valid_video_id",
    "probe_ffprobe",
    "probe_po_token_provider",
    "probe_tool",
    "probe_youtube_tools",
    "sanitize_download_error",
    "yt_dlp_version_age_days",
]
