"""Manual API E2E check for video asset metadata verification.

This script talks to a running fast-domain API server. It intentionally performs
real multipart uploads, ffprobe-backed verification work, and cleanup through the
task API, so it is a runtime check rather than a pytest test.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import httpx

from fast_domain.config import config as fast_domain_config
from fast_domain.scripts._asset_e2e_client import (
    CheckFailure,
    fetch_runtime_info,
    get_asset_item,
    login,
    probe_media_url,
    run_task_sync,
)
from fast_domain.scripts._asset_e2e_client import (
    cleanup_asset as _cleanup_asset,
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
from fast_domain.scripts._e2e_cli import (
    add_common_e2e_arguments,
    parse_choice_list,
    run_e2e_main,
)

CASE_NAMES = (
    "omitted-video",
    "wrong-video",
    "mixed-video",
    "audio-image",
    "unsupported-video",
)
DEFAULT_CASES = ("omitted-video", "wrong-video", "unsupported-video")
VIDEO_FINAL_STATUSES = {"verified", "mismatch"}


@dataclass(frozen=True)
class FixturePaths:
    root: Path
    video_mp4: Path
    mixed_video_mp4: Path
    audio_mp3: Path
    image_png: Path
    video_webm: Path
    video_mov: Path


@dataclass
class CheckConfig:
    base_url: str
    email: str
    password: str
    fixture_dir: Path
    cases: list[str]
    title_prefix: str
    timeout_seconds: float
    media_probe_bytes: int
    purge: bool
    keep_on_failure: bool
    generate_fixtures: bool
    ffmpeg_binary: str


def default_fixture_dir() -> Path:
    return Path(fast_domain_config.data_path) / "e2e_fixtures" / "video_verification"


def fixture_paths(root: Path) -> FixturePaths:
    return FixturePaths(
        root=root,
        video_mp4=root / "video_mp4_cfr30_h264_aac.mp4",
        mixed_video_mp4=root / "video_mp4_mixedfps_concat.mp4",
        audio_mp3=root / "audio_mp3_sample.mp3",
        image_png=root / "image_png_sample.png",
        video_webm=root / "video_webm_vp9.webm",
        video_mov=root / "video_mov_prores.mov",
    )


def parse_cases(raw_cases: str) -> list[str]:
    return parse_choice_list(raw_cases, choices=CASE_NAMES, label="case")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run a manual API E2E check for video asset metadata verification. "
            "Start the fast-domain API server before running this script."
        )
    )
    add_common_e2e_arguments(
        parser,
        title_prefix="fast-domain video verification e2e",
        timeout_seconds=60 * 10,
    )
    parser.add_argument(
        "--fixture-dir",
        type=Path,
        default=default_fixture_dir(),
        help="directory containing or receiving media fixtures",
    )
    parser.add_argument(
        "--cases",
        type=parse_cases,
        default=list(DEFAULT_CASES),
        help=(
            "comma-separated cases: omitted-video,wrong-video,mixed-video,"
            "audio-image,unsupported-video,all"
        ),
    )
    parser.add_argument(
        "--no-generate-fixtures",
        action="store_true",
        help="fail when fixtures are missing instead of generating them with ffmpeg",
    )
    parser.add_argument(
        "--ffmpeg-binary",
        default=getattr(fast_domain_config.assets, "youtube_download_ffmpeg_binary", "ffmpeg"),
        help="ffmpeg executable used when generating fixtures",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> CheckConfig:
    return CheckConfig(
        base_url=str(args.base_url).rstrip("/"),
        email=args.email,
        password=args.password,
        fixture_dir=Path(args.fixture_dir),
        cases=list(args.cases),
        title_prefix=args.title_prefix,
        timeout_seconds=args.timeout,
        media_probe_bytes=args.media_probe_bytes,
        purge=not args.skip_purge,
        keep_on_failure=args.keep_on_failure,
        generate_fixtures=not args.no_generate_fixtures,
        ffmpeg_binary=args.ffmpeg_binary,
    )


def _run_ffmpeg(command: list[str], *, label: str) -> None:
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise CheckFailure(f"ffmpeg binary not found while generating {label}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CheckFailure(f"ffmpeg timed out while generating {label}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        raise CheckFailure(
            f"ffmpeg failed while generating {label}: {stderr or exc}"
        ) from exc


def ensure_fixtures(paths: FixturePaths, *, generate: bool, ffmpeg_binary: str) -> None:
    required = [
        paths.video_mp4,
        paths.mixed_video_mp4,
        paths.audio_mp3,
        paths.image_png,
        paths.video_webm,
        paths.video_mov,
    ]
    missing = [path for path in required if not path.exists()]
    if not missing:
        return
    if not generate:
        missing_names = ", ".join(path.name for path in missing)
        raise CheckFailure(f"fixture file(s) missing in {paths.root}: {missing_names}")

    paths.root.mkdir(parents=True, exist_ok=True)
    resolved_ffmpeg = shutil.which(ffmpeg_binary)
    if resolved_ffmpeg is None:
        missing_names = ", ".join(path.name for path in missing)
        raise CheckFailure(
            f"fixture file(s) missing and ffmpeg is unavailable: {missing_names}"
        )

    if not paths.video_mp4.exists():
        _run_ffmpeg(
            [
                resolved_ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x120:rate=30:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=1000:duration=1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(paths.video_mp4),
            ],
            label=paths.video_mp4.name,
        )

    if not paths.mixed_video_mp4.exists():
        _run_ffmpeg(
            [
                resolved_ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x120:rate=15:duration=1",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x120:rate=30:duration=1",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-vsync",
                "vfr",
                str(paths.mixed_video_mp4),
            ],
            label=paths.mixed_video_mp4.name,
        )

    if not paths.audio_mp3.exists():
        _run_ffmpeg(
            [
                resolved_ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                "-q:a",
                "9",
                "-acodec",
                "libmp3lame",
                str(paths.audio_mp3),
            ],
            label=paths.audio_mp3.name,
        )

    if not paths.image_png.exists():
        _run_ffmpeg(
            [
                resolved_ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=16x16",
                "-frames:v",
                "1",
                str(paths.image_png),
            ],
            label=paths.image_png.name,
        )

    if not paths.video_webm.exists():
        paths.video_webm.write_bytes(b"not an mp4")

    if not paths.video_mov.exists():
        paths.video_mov.write_bytes(b"not an mp4")


def ensure_assets_ready(client: httpx.Client) -> None:
    assets_info, root_path = fetch_runtime_info(client)
    if assets_info.get("enabled") is not True or assets_info.get("status") != "ok":
        raise CheckFailure(
            "Assets runtime is not ready: "
            f"enabled={assets_info.get('enabled')} status={assets_info.get('status')} "
            f"base_url={client.base_url} app.root_path={root_path}"
        )


def create_video_asset(
    client: httpx.Client,
    *,
    path: Path,
    title: str,
    fields: dict[str, Any],
) -> int:
    data = {
        "title": title,
        "group": "e2e",
        "visibility": "admin",
        "meta": json.dumps({"created_by": "fast_domain.scripts.video_asset_verification_e2e"}),
    }
    data.update({key: str(value) for key, value in fields.items()})
    with path.open("rb") as file_obj:
        response = client.post(
            "/assets/videos",
            files={"file": (path.name, file_obj, "video/mp4")},
            data=data,
        )
    _require_status(response, 200, label=f"create video asset {path.name}")
    item = _item(_json(response, label=f"create video asset {path.name}"), label="create video asset")
    asset_id = item.get("id")
    if not isinstance(asset_id, int):
        raise CheckFailure("create video response did not include integer item.id")
    if item.get("verification_status") != "pending":
        raise CheckFailure(f"create video did not start pending verification: {item}")
    content_url = item.get("content_url")
    if not isinstance(content_url, str) or not content_url:
        raise CheckFailure("create video response did not include content_url")
    return asset_id


def create_audio_asset(client: httpx.Client, *, path: Path, title: str) -> int:
    with path.open("rb") as file_obj:
        response = client.post(
            "/assets/audios",
            files={"file": (path.name, file_obj, "audio/mpeg")},
            data={
                "title": title,
                "group": "e2e",
                "duration_ms": "1",
                "visibility": "admin",
                "meta": json.dumps({"created_by": "fast_domain.scripts.video_asset_verification_e2e"}),
            },
        )
    _require_status(response, 200, label=f"create audio asset {path.name}")
    item = _item(_json(response, label=f"create audio asset {path.name}"), label="create audio asset")
    asset_id = item.get("id")
    if not isinstance(asset_id, int):
        raise CheckFailure("create audio response did not include integer item.id")
    if item.get("verification_status") != "pending":
        raise CheckFailure(f"create audio did not start pending verification: {item}")
    return asset_id


def create_image_asset(client: httpx.Client, *, path: Path, title: str) -> int:
    with path.open("rb") as file_obj:
        response = client.post(
            "/assets/images",
            files={"file": (path.name, file_obj, "image/png")},
            data={
                "title": title,
                "group": "e2e",
                "visibility": "admin",
                "meta": json.dumps({"created_by": "fast_domain.scripts.video_asset_verification_e2e"}),
            },
        )
    _require_status(response, 200, label=f"create image asset {path.name}")
    item = _item(_json(response, label=f"create image asset {path.name}"), label="create image asset")
    asset_id = item.get("id")
    if not isinstance(asset_id, int):
        raise CheckFailure("create image response did not include integer item.id")
    if item.get("verification_status") != "not_required":
        raise CheckFailure(f"image verification_status should be not_required: {item}")
    for field_name in ("width", "height"):
        if not isinstance(item.get(field_name), int) or item[field_name] <= 0:
            raise CheckFailure(f"image {field_name} was not detected: {item}")
    return asset_id


def create_unsupported_video(client: httpx.Client, *, path: Path, content_type: str) -> None:
    with path.open("rb") as file_obj:
        response = client.post(
            "/assets/videos",
            files={"file": (path.name, file_obj, content_type)},
            data={
                "title": f"unsupported {path.name}",
                "group": "e2e",
                "visibility": "admin",
            },
        )
    if response.status_code < 400:
        raise CheckFailure(
            f"unsupported video {path.name} unexpectedly succeeded: {response.text[:1000]}"
        )
    print(f"      {path.name} rejected with HTTP {response.status_code}")


def verify_asset(client: httpx.Client, *, asset_id: int) -> None:
    run_task_sync(
        client,
        task_name="assets.verify",
        parameters={"asset_ids": str(asset_id)},
    )


def assert_video_verified(item: dict[str, Any], *, expect_mismatch: bool = False) -> None:
    status = item.get("verification_status")
    allowed_statuses = {"mismatch"} if expect_mismatch else VIDEO_FINAL_STATUSES
    if status not in allowed_statuses:
        raise CheckFailure(f"video verification_status is unexpected: {status} item={item}")
    for field_name in ("width", "height", "fps", "duration_ms"):
        value = item.get(field_name)
        if not isinstance(value, (int, float)) or value <= 0:
            raise CheckFailure(f"video {field_name} was not measured: {item}")
    codec = item.get("codec")
    if not isinstance(codec, str) or not codec:
        raise CheckFailure(f"video codec was not measured: {item}")


def assert_audio_verified(item: dict[str, Any]) -> None:
    status = item.get("verification_status")
    if status not in VIDEO_FINAL_STATUSES:
        raise CheckFailure(f"audio verification_status is unexpected: {status} item={item}")
    duration_ms = item.get("duration_ms")
    if not isinstance(duration_ms, int) or duration_ms <= 0:
        raise CheckFailure(f"audio duration_ms was not measured: {item}")


def cleanup_asset(
    client: httpx.Client,
    config: CheckConfig,
    *,
    asset_id: int,
    soft_deleted: bool,
) -> bool:
    return _cleanup_asset(
        client,
        asset_id=asset_id,
        soft_deleted=soft_deleted,
        purge=config.purge,
        keep_on_failure=config.keep_on_failure,
    )


def register_asset(asset_ids: list[int], asset_id: int) -> int:
    asset_ids.append(asset_id)
    return asset_id


def run_video_case(
    client: httpx.Client,
    config: CheckConfig,
    *,
    path: Path,
    case_name: str,
    fields: dict[str, Any],
    created_asset_ids: list[int],
    expect_mismatch: bool = False,
) -> None:
    title = f"{config.title_prefix} {case_name} {int(time.time())}"
    asset_id = register_asset(
        created_asset_ids,
        create_video_asset(client, path=path, title=title, fields=fields),
    )
    print(f"      asset_id={asset_id}")
    verify_asset(client, asset_id=asset_id)
    item = get_asset_item(client, asset_id=asset_id)
    assert_video_verified(item, expect_mismatch=expect_mismatch)
    content_url = item.get("content_url")
    if not isinstance(content_url, str) or not content_url:
        raise CheckFailure(f"video content_url is missing after verification: {item}")
    byte_count = probe_media_url(
        client,
        url=content_url,
        max_bytes=config.media_probe_bytes,
    )
    print(
        "      "
        f"status={item.get('verification_status')} "
        f"fps={item.get('fps')} codec={item.get('codec')} "
        f"{content_url} -> {byte_count} bytes"
    )


def run_audio_image_case(
    client: httpx.Client,
    config: CheckConfig,
    *,
    fixtures: FixturePaths,
    created_asset_ids: list[int],
) -> None:
    audio_id = register_asset(
        created_asset_ids,
        create_audio_asset(
            client,
            path=fixtures.audio_mp3,
            title=f"{config.title_prefix} audio {int(time.time())}",
        ),
    )
    verify_asset(client, asset_id=audio_id)
    audio_item = get_asset_item(client, asset_id=audio_id)
    assert_audio_verified(audio_item)
    audio_url = audio_item.get("content_url")
    if isinstance(audio_url, str) and audio_url:
        byte_count = probe_media_url(client, url=audio_url, max_bytes=config.media_probe_bytes)
        print(f"      audio_id={audio_id} {audio_url} -> {byte_count} bytes")

    image_id = register_asset(
        created_asset_ids,
        create_image_asset(
            client,
            path=fixtures.image_png,
            title=f"{config.title_prefix} image {int(time.time())}",
        ),
    )
    image_item = get_asset_item(client, asset_id=image_id)
    image_url = image_item.get("content_url")
    if isinstance(image_url, str) and image_url:
        byte_count = probe_media_url(client, url=image_url, max_bytes=config.media_probe_bytes)
        print(
            "      "
            f"image_id={image_id} width={image_item.get('width')} "
            f"height={image_item.get('height')} {image_url} -> {byte_count} bytes"
        )


def run_case(
    client: httpx.Client,
    config: CheckConfig,
    fixtures: FixturePaths,
    *,
    case_name: str,
    created_asset_ids: list[int],
) -> None:
    if case_name == "omitted-video":
        run_video_case(
            client,
            config,
            path=fixtures.video_mp4,
            case_name=case_name,
            fields={},
            created_asset_ids=created_asset_ids,
        )
        return
    if case_name == "wrong-video":
        run_video_case(
            client,
            config,
            path=fixtures.video_mp4,
            case_name=case_name,
            fields={"width": 1, "height": 1, "fps": 1, "duration_ms": 1, "codec": "incorrect-codec"},
            created_asset_ids=created_asset_ids,
            expect_mismatch=True,
        )
        return
    if case_name == "mixed-video":
        run_video_case(
            client,
            config,
            path=fixtures.mixed_video_mp4,
            case_name=case_name,
            fields={},
            created_asset_ids=created_asset_ids,
        )
        return
    if case_name == "audio-image":
        run_audio_image_case(
            client,
            config,
            fixtures=fixtures,
            created_asset_ids=created_asset_ids,
        )
        return
    if case_name == "unsupported-video":
        create_unsupported_video(client, path=fixtures.video_webm, content_type="video/webm")
        create_unsupported_video(client, path=fixtures.video_mov, content_type="video/quicktime")
        return
    raise CheckFailure(f"unsupported case: {case_name}")


def run_check(config: CheckConfig) -> None:
    fixtures = fixture_paths(config.fixture_dir)
    ensure_fixtures(
        fixtures,
        generate=config.generate_fixtures,
        ffmpeg_binary=config.ffmpeg_binary,
    )

    timeout = httpx.Timeout(config.timeout_seconds, connect=10.0)
    created_asset_ids: list[int] = []
    soft_deleted_asset_ids: set[int] = set()
    cleaned_asset_ids: set[int] = set()

    with httpx.Client(
        base_url=config.base_url,
        timeout=timeout,
        follow_redirects=True,
    ) as client:
        try:
            print(f"base_url={config.base_url}")
            print(f"fixture_dir={fixtures.root}")
            print(f"[1/5] login as {config.email}")
            login(client, email=config.email, password=config.password)

            print("[2/5] verify assets runtime readiness")
            ensure_assets_ready(client)

            print("[3/5] run verification cases")
            for case_name in config.cases:
                print(f"      case={case_name}")
                start_index = len(created_asset_ids)
                run_case(
                    client,
                    config,
                    fixtures,
                    case_name=case_name,
                    created_asset_ids=created_asset_ids,
                )
                for asset_id in created_asset_ids[start_index:]:
                    soft_deleted = asset_id in soft_deleted_asset_ids
                    cleanup_asset(client, config, asset_id=asset_id, soft_deleted=soft_deleted)
                    soft_deleted_asset_ids.add(asset_id)
                    cleaned_asset_ids.add(asset_id)

            print("[4/5] cleanup created assets")
            for asset_id in created_asset_ids:
                if asset_id in cleaned_asset_ids:
                    continue
                soft_deleted = asset_id in soft_deleted_asset_ids
                cleanup_asset(client, config, asset_id=asset_id, soft_deleted=soft_deleted)
                soft_deleted_asset_ids.add(asset_id)
                cleaned_asset_ids.add(asset_id)

            print("[5/5] completed")
        except Exception:
            if created_asset_ids and not config.keep_on_failure:
                for asset_id in created_asset_ids:
                    if asset_id in cleaned_asset_ids:
                        continue
                    try:
                        soft_deleted = asset_id in soft_deleted_asset_ids
                        cleanup_asset(client, config, asset_id=asset_id, soft_deleted=soft_deleted)
                        soft_deleted_asset_ids.add(asset_id)
                        cleaned_asset_ids.add(asset_id)
                    except Exception as cleanup_exc:
                        print(
                            f"WARNING: failed to clean up asset_id={asset_id}: {cleanup_exc}",
                            file=sys.stderr,
                        )
            raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = config_from_args(args)
    return run_e2e_main(
        run_check, config, kept_message="Created assets were kept for debugging."
    )


if __name__ == "__main__":
    raise SystemExit(main())
