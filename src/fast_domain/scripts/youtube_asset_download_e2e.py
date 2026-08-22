"""Manual API E2E check for YouTube asset downloads.

This script talks to a running fast-domain API server. It intentionally performs
real network and yt-dlp work, so it is a runtime check rather than a pytest test.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Sequence

import httpx

from fast_domain.config import config as fast_domain_config
from fast_domain.scripts._asset_e2e_client import (
    CheckFailure,
    get_asset_item,
    login,
    probe_media_url,
    purge_asset,
    run_task_sync,
    soft_delete_asset,
    verify_purge_result,
)
from fast_domain.scripts._asset_e2e_client import (
    item as _item,
)
from fast_domain.scripts._asset_e2e_client import (
    json_object as _json,
)
from fast_domain.scripts._asset_e2e_client import (
    require_status as _require_status,
)

DOWNLOAD_MODE_URL_FIELDS: dict[str, tuple[str, ...]] = {
    "normal": ("download_content_url",),
    "audio_only": ("download_audio_content_url",),
    "video_only": ("download_video_content_url",),
    "split_av": ("download_audio_content_url", "download_video_content_url"),
}
ALL_DOWNLOAD_URL_FIELDS = (
    "download_content_url",
    "download_audio_content_url",
    "download_video_content_url",
)
SAMPLE_YOUTUBE_URLS = (
    "https://www.youtube.com/watch?v=6LMC4YxpU2g",
    "https://www.youtube.com/watch?v=Qj1HMkqLK1Q",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw",
)
YT_DLP_STALE_VERSION_DAYS = 90


@dataclass
class CheckConfig:
    base_url: str
    email: str
    password: str
    youtube_url: str
    modes: list[str]
    title_prefix: str
    timeout_seconds: float
    media_probe_bytes: int
    purge: bool
    keep_on_failure: bool


def parse_modes(raw_modes: str) -> list[str]:
    raw_values = [mode.strip() for mode in raw_modes.split(",") if mode.strip()]
    if not raw_values:
        raise argparse.ArgumentTypeError("at least one download mode is required")

    deduplicated: list[str] = []
    for raw_value in raw_values:
        modes = DOWNLOAD_MODE_URL_FIELDS if raw_value == "all" else (raw_value,)
        for mode in modes:
            if mode not in DOWNLOAD_MODE_URL_FIELDS:
                choices = ", ".join((*DOWNLOAD_MODE_URL_FIELDS, "all"))
                raise argparse.ArgumentTypeError(
                    f"invalid download mode: {mode}; choices: {choices}"
                )
            if mode not in deduplicated:
                deduplicated.append(mode)
    return deduplicated


def expected_url_fields_for_mode(mode: str) -> tuple[str, ...]:
    try:
        return DOWNLOAD_MODE_URL_FIELDS[mode]
    except KeyError as exc:
        raise CheckFailure(f"unsupported download mode: {mode}") from exc


def build_parser() -> argparse.ArgumentParser:
    default_port = fast_domain_config.server_port or "8110"
    parser = argparse.ArgumentParser(
        description=(
            "Run a manual API E2E check for YouTube asset download modes. "
            "Start the fast-domain API server before running this script."
        )
    )
    parser.add_argument(
        "--base-url",
        default=f"http://localhost:{default_port}",
        help="fast-domain API base URL",
    )
    parser.add_argument(
        "--email",
        default=fast_domain_config.auth.default_admin_email,
        help="admin email for /auth/login",
    )
    parser.add_argument(
        "--password",
        default=fast_domain_config.auth.default_admin_password,
        help="admin password for /auth/login",
    )
    parser.add_argument(
        "--youtube-url",
        default=None,
        help="YouTube URL used for the real yt-dlp download check",
    )
    parser.add_argument(
        "--sample-index",
        type=int,
        choices=range(1, len(SAMPLE_YOUTUBE_URLS) + 1),
        default=1,
        metavar=f"1-{len(SAMPLE_YOUTUBE_URLS)}",
        help="built-in sample YouTube URL to use when --youtube-url is omitted",
    )
    parser.add_argument(
        "--modes",
        type=parse_modes,
        default=list(DOWNLOAD_MODE_URL_FIELDS),
        help="comma-separated modes: normal,audio_only,video_only,split_av,all",
    )
    parser.add_argument(
        "--title-prefix",
        default="fast-domain youtube download e2e",
        help="title prefix for the temporary YouTube asset",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60 * 30,
        help="HTTP timeout in seconds; downloads may take several minutes",
    )
    parser.add_argument(
        "--media-probe-bytes",
        type=int,
        default=4096,
        help="maximum bytes to read from each media endpoint",
    )
    parser.add_argument(
        "--skip-purge",
        action="store_true",
        help="stop after soft delete without running assets.purge",
    )
    parser.add_argument(
        "--keep-on-failure",
        action="store_true",
        help="leave created asset untouched when a check fails",
    )
    return parser


def _yt_dlp_version_age_days(version: str, *, today: date | None = None) -> int | None:
    try:
        version_date = datetime.strptime(version, "%Y.%m.%d").date()
    except ValueError:
        return None
    return ((today or date.today()) - version_date).days


def ensure_youtube_download_ready(client: httpx.Client) -> None:
    response = client.get("/info", params={"include_assets_fs": "false"})
    _require_status(response, 200, label="runtime info")
    data = _json(response, label="runtime info")
    app_info = data.get("app", {}) if isinstance(data.get("app"), dict) else {}
    root_path = app_info.get("root_path", "")
    youtube_download = (
        data.get("assets", {})
        if isinstance(data.get("assets"), dict)
        else {}
    ).get("youtube_download", {})
    if not isinstance(youtube_download, dict):
        raise CheckFailure(
            "/info response did not include assets.youtube_download. "
            f"base_url={client.base_url} app.root_path={root_path}"
        )

    status = youtube_download.get("status")
    if status != "ok":
        raise CheckFailure(
            "YouTube download runtime is not ready: "
            f"enabled={youtube_download.get('enabled')} status={status} "
            f"base_url={client.base_url} app.root_path={root_path}"
        )

    tools = youtube_download.get("tools")
    if not isinstance(tools, list):
        raise CheckFailure(
            "/info response did not include YouTube download tool details"
        )
    tools_by_name = {
        tool.get("name"): tool
        for tool in tools
        if isinstance(tool, dict) and isinstance(tool.get("name"), str)
    }
    yt_dlp = tools_by_name.get("yt-dlp")
    if yt_dlp is None:
        raise CheckFailure("/info response did not include yt-dlp runtime details")
    version = yt_dlp.get("version")
    resolved_path = yt_dlp.get("resolved_path")
    print(
        "      yt-dlp: "
        f"{resolved_path or 'NOT FOUND'} version={version or 'UNKNOWN'}"
    )
    for name in ("node", "yt-dlp-ejs"):
        tool = tools_by_name.get(name)
        if tool is None:
            raise CheckFailure(f"/info response did not include {name} runtime details")
        print(
            f"      {name}: {tool.get('resolved_path') or 'project environment'} "
            f"version={tool.get('version') or 'UNKNOWN'}"
        )
    if isinstance(version, str):
        version_age_days = _yt_dlp_version_age_days(version)
        if version_age_days is not None and version_age_days > YT_DLP_STALE_VERSION_DAYS:
            raise CheckFailure(
                f"yt-dlp version {version} at {resolved_path or 'unknown path'} is "
                f"{version_age_days} days old; update yt-dlp before retrying"
            )


def create_youtube_asset(client: httpx.Client, config: CheckConfig) -> int:
    title = f"{config.title_prefix} {int(time.time())}"
    response = client.post(
        "/assets/youtubes",
        json={
            "title": title,
            "youtube_url": config.youtube_url,
            "visibility": "admin",
            "download_requested": True,
            "download_mode": config.modes[0],
            "meta": {
                "created_by": "fast_domain.scripts.youtube_asset_download_e2e",
            },
        },
    )
    _require_status(response, 200, label="create YouTube asset")
    item = _item(_json(response, label="create YouTube asset"), label="create YouTube asset")
    asset_id = item.get("id")
    if not isinstance(asset_id, int):
        raise CheckFailure("create response did not include integer item.id")
    return asset_id


def update_download_mode(client: httpx.Client, *, asset_id: int, mode: str) -> None:
    response = client.patch(
        f"/assets/youtubes/{asset_id}/download",
        json={
            "download_requested": True,
            "download_mode": mode,
        },
    )
    _require_status(response, 200, label=f"update download mode {mode}")


def verify_download_urls_for_mode(item: dict[str, Any], *, mode: str) -> list[str]:
    expected_fields = set(expected_url_fields_for_mode(mode))
    urls: list[str] = []

    for field_name in ALL_DOWNLOAD_URL_FIELDS:
        value = item.get(field_name)
        if field_name in expected_fields:
            if not isinstance(value, str) or not value:
                raise CheckFailure(f"{field_name} is required for mode={mode}")
            urls.append(value)
        elif value not in (None, ""):
            raise CheckFailure(f"{field_name} should be empty for mode={mode}")

    return urls


def expect_not_found(client: httpx.Client, *, path_or_url: str, label: str) -> None:
    response = client.get(path_or_url)
    _require_status(response, {404, 410}, label=label)


def cleanup_asset_after_failure(
    client: httpx.Client,
    config: CheckConfig,
    *,
    asset_id: int,
    soft_deleted: bool,
) -> None:
    if config.keep_on_failure:
        return

    if not soft_deleted:
        soft_delete_asset(client, asset_id=asset_id)
        soft_deleted = True
        print(f"Cleaned up asset_id={asset_id} with soft delete after failure.")

    if config.purge and soft_deleted:
        purge_asset(client, asset_id=asset_id)
        print(f"Purged asset_id={asset_id} after failure.")


def run_check(config: CheckConfig) -> None:
    timeout = httpx.Timeout(config.timeout_seconds, connect=10.0)
    latest_media_urls: list[str] = []
    asset_id: int | None = None
    soft_deleted = False

    with httpx.Client(
        base_url=config.base_url,
        timeout=timeout,
        follow_redirects=True,
    ) as client:
        try:
            print(f"base_url={config.base_url}")
            print(f"[1/7] login as {config.email}")
            login(client, email=config.email, password=config.password)

            print("[2/7] verify YouTube download runtime readiness")
            ensure_youtube_download_ready(client)

            print("[3/7] create YouTube asset")
            asset_id = create_youtube_asset(client, config)
            print(f"      asset_id={asset_id}")

            for mode in config.modes:
                print(f"[4/7] download mode={mode}")
                update_download_mode(client, asset_id=asset_id, mode=mode)
                run_task_sync(
                    client,
                    task_name="assets.youtube.download",
                    parameters={"asset_ids": str(asset_id), "force": True},
                )
                item = get_asset_item(client, asset_id=asset_id)
                if item.get("download_status") != "downloaded":
                    raise CheckFailure(
                        f"download_status is not downloaded for mode={mode}: "
                        f"{item.get('download_status')} error={item.get('download_error')}"
                    )
                latest_media_urls = verify_download_urls_for_mode(item, mode=mode)
                for url in latest_media_urls:
                    byte_count = probe_media_url(
                        client,
                        url=url,
                        max_bytes=config.media_probe_bytes,
                    )
                    print(f"      {url} -> {byte_count} bytes")

            print("[5/7] soft delete asset through API")
            soft_delete_asset(client, asset_id=asset_id)
            soft_deleted = True
            expect_not_found(
                client,
                path_or_url=f"/assets/items/{asset_id}",
                label="read soft-deleted asset",
            )
            for url in latest_media_urls:
                expect_not_found(client, path_or_url=url, label=f"read soft-deleted media {url}")

            if config.purge:
                print("[6/7] purge asset with retention_days=0")
                purge_result = purge_asset(client, asset_id=asset_id)
                verify_purge_result(purge_result, asset_id=asset_id)
                expect_not_found(
                    client,
                    path_or_url=f"/assets/items/{asset_id}",
                    label="read purged asset",
                )
                for url in latest_media_urls:
                    expect_not_found(client, path_or_url=url, label=f"read purged media {url}")
            else:
                print("[6/7] purge skipped")

            print("[7/7] completed")
        except Exception:
            if asset_id is not None:
                try:
                    cleanup_asset_after_failure(
                        client,
                        config,
                        asset_id=asset_id,
                        soft_deleted=soft_deleted,
                    )
                except Exception as cleanup_exc:
                    print(
                        f"WARNING: failed to clean up asset_id={asset_id}: {cleanup_exc}",
                        file=sys.stderr,
                    )
            raise


def config_from_args(args: argparse.Namespace) -> CheckConfig:
    youtube_url = args.youtube_url or SAMPLE_YOUTUBE_URLS[args.sample_index - 1]
    return CheckConfig(
        base_url=str(args.base_url).rstrip("/"),
        email=args.email,
        password=args.password,
        youtube_url=youtube_url,
        modes=list(args.modes),
        title_prefix=args.title_prefix,
        timeout_seconds=args.timeout,
        media_probe_bytes=args.media_probe_bytes,
        purge=not args.skip_purge,
        keep_on_failure=args.keep_on_failure,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = config_from_args(args)

    try:
        run_check(config)
    except CheckFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if config.keep_on_failure:
            print("Created asset was kept for debugging.", file=sys.stderr)
        return 1
    except httpx.ConnectError as exc:
        print(
            f"ERROR: could not connect to {config.base_url}. "
            "Start the fast-domain API server first, or pass --base-url for the running server.",
            file=sys.stderr,
        )
        print(f"DETAIL: {exc}", file=sys.stderr)
        return 1
    except httpx.RequestError as exc:
        print(f"ERROR: HTTP request failed for {config.base_url}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
