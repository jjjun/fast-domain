"""YouTube video id parsing and the canonical watch URL."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit


def extract_video_id(url: str) -> str | None:
    if not url:
        return None

    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    path = parts.path.rstrip("/")

    if host == "youtu.be":
        video_id = path.lstrip("/").split("/", 1)[0]
        return video_id if is_valid_video_id(video_id) else None

    if host == "youtube.com" or host.endswith(".youtube.com"):
        if path == "/watch":
            video_id = (parse_qs(parts.query).get("v") or [""])[0]
            return video_id if is_valid_video_id(video_id) else None

        match = re.fullmatch(r"/embed/([a-zA-Z0-9_-]{11})", path)
        if match:
            return match.group(1)

        match = re.fullmatch(r"/v/([a-zA-Z0-9_-]{11})", path)
        if match:
            return match.group(1)

    return None


def is_valid_video_id(video_id: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id or ""))


def canonical_youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"
