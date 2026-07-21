from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys

from repom.config import config as repom_config

from fast_domain.config import config as fast_domain_config
from fast_domain.info.service import (
    YT_DLP_STALE_VERSION_DAYS,
    collect_file_descriptor_info,
    collect_runtime_info_sync,
)


async def _test_redis_connection() -> str:
    if not fast_domain_config.arq.enable:
        return "Not enabled"

    close_pool = None
    try:
        from fast_domain.arq.dependencies import close_redis_pool, get_redis_pool

        close_pool = close_redis_pool
        pool = await get_redis_pool()
        pong = await asyncio.wait_for(pool.ping(), timeout=3)
        if pong in (b"PONG", "PONG", True):
            return "Connected"
        return f"Unexpected response: {pong}"
    except ImportError as exc:
        return f"Missing arq: {str(exc)[:50]}"
    except Exception as exc:
        return f"Failed: {str(exc)[:50]}"
    finally:
        if close_pool is not None:
            try:
                await close_pool()
            except Exception:
                pass


def test_redis_connection() -> str:
    previous_disable_level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        return asyncio.run(_test_redis_connection())
    except RuntimeError as exc:
        return f"Error: {str(exc)[:50]}"
    finally:
        logging.disable(previous_disable_level)


def display_info(*, json_output: bool = False) -> None:
    info = collect_runtime_info_sync()

    if json_output:
        print(json.dumps(info.to_dict()))
        return

    print("=" * 60)
    print("fast-domain Runtime Information")
    print("=" * 60)
    print()

    print("[App]")
    print(f"  Root Path         : {info.app.root_path}")
    print(f"  Data Path         : {info.app.data_path}")
    print(f"  Tasks Enabled     : {info.app.tasks_enabled}")
    print(f"  Assets Enabled    : {info.app.assets_enabled}")
    print(f"  Auth Enabled      : {info.app.auth_enabled}")
    print(f"  Arq Enabled       : {info.app.arq_enabled}")
    print(f"  Task Log Count    : {info.app.task_log_count}")
    print()

    print("[Database]")
    print(f"  Backend           : {info.database.backend}")
    print(f"  Target            : {info.database.target}")
    print(f"  Size Bytes        : {info.database.size_bytes}")
    print(f"  Size              : {info.database.size_text}")
    print(f"  Status            : {info.database.status}")
    if info.database.error:
        print(f"  Error             : {info.database.error}")
    print()

    print("[Assets]")
    print(f"  Enabled           : {info.assets.enabled}")
    print(f"  Upload Root       : {info.assets.upload_root}")
    print(f"  Filesystem Size   : {info.assets.filesystem_size_text}")
    print(f"  Filesystem Bytes  : {info.assets.filesystem_size_bytes}")
    print(f"  File Count        : {info.assets.filesystem_file_count}")
    print(f"  Status            : {info.assets.status}")
    if info.assets.error:
        print(f"  Error             : {info.assets.error}")
    print()

    print("[YouTube Downloads]")
    print(f"  Enable            : {info.assets.youtube_download.enabled}")
    print(f"  Status            : {info.assets.youtube_download.status}")
    for tool in info.assets.youtube_download.tools:
        resolved_path = tool.resolved_path or "NOT FOUND"
        detail = tool.version or tool.error
        print(
            f"  {tool.name:<17} : "
            f"{tool.status} ({tool.configured_binary} -> {resolved_path})"
        )
        if detail:
            print(f"  {tool.name:<17}   {detail}")
        if tool.status == "below_minimum_version":
            print(
                "  WARNING           : "
                f"{tool.name} is below the supported minimum {tool.minimum_version}"
            )
        if (
            tool.name == "yt-dlp"
            and tool.version_age_days is not None
            and tool.version_age_days > YT_DLP_STALE_VERSION_DAYS
        ):
            print(
                "  WARNING           : yt-dlp is "
                f"{tool.version_age_days} days old; update it before YouTube downloads"
            )
    print()

    print("[Arq Configuration]")
    print(f"  Enable            : {fast_domain_config.arq.enable}")
    print(f"  Redis Host        : {repom_config.redis.host}")
    print(f"  Redis Port        : {repom_config.redis.port}")
    print(f"  Redis Database    : {repom_config.redis.database}")
    print(f"  Docker Start Wait : {fast_domain_config.arq.redis_docker_start_timeout}")
    print(f"  Redis Status      : {test_redis_connection()}")
    print()

    fd_info = collect_file_descriptor_info()
    print("[File Descriptors]")
    print(f"  Status            : {fd_info.status}")
    print(f"  PID               : {fd_info.pid}")
    print(f"  Open FDs          : {fd_info.open_fd_count}")
    print(f"  Open Handles      : {fd_info.open_handle_count}")
    print(f"  FD Soft Limit     : {fd_info.fd_limit_soft}")
    print(f"  FD Hard Limit     : {fd_info.fd_limit_hard}")
    print(f"  FD Usage Ratio    : {fd_info.fd_usage_ratio}")
    print(f"  Connections       : {fd_info.connection_count}")
    print(f"  By Status         : {fd_info.connections_by_status}")
    print(f"  By Protocol       : {fd_info.connections_by_protocol}")
    print(f"  By Local Port     : {fd_info.connections_by_local_port}")
    if fd_info.error:
        print(f"  Error             : {fd_info.error}")
    print()

    print("[Environment]")
    print(f"  EXEC_ENV          : {os.getenv('EXEC_ENV', 'dev')}")
    print(f"  CONFIG_HOOK       : {os.getenv('CONFIG_HOOK', 'Not set')}")
    print()

    print("=" * 60)


def main() -> int:
    parser = argparse.ArgumentParser(description="Show fast-domain runtime information.")
    parser.add_argument("--json", action="store_true", help="Emit runtime information as JSON")
    args = parser.parse_args()

    try:
        display_info(json_output=args.json)
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
