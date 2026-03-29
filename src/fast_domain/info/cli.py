from __future__ import annotations

import asyncio
import os
import sys

from fast_domain.config import config as fast_domain_config
from fast_domain.info.service import collect_runtime_info_sync, format_size


async def _test_redis_connection() -> str:
    if not fast_domain_config.arq.enable:
        return "Not enabled"

    close_pool = None
    try:
        from fast_domain.arq.dependencies import get_redis_pool, close_redis_pool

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
    try:
        return asyncio.run(_test_redis_connection())
    except RuntimeError as exc:
        return f"Error: {str(exc)[:50]}"


def display_info() -> None:
    info = collect_runtime_info_sync()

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
    print(f"  Logical Total     : {info.assets.logical_total_size_text}")
    print(f"  Active Total      : {info.assets.active_total_size_text}")
    print(f"  Deleted Total     : {info.assets.deleted_total_size_text}")
    print(f"  Status            : {info.assets.status}")
    if info.assets.error:
        print(f"  Error             : {info.assets.error}")
    print("  By Type:")
    for asset_type, total_size in sorted(info.assets.by_type.items()):
        print(f"    {asset_type:<16} {format_size(total_size)} ({total_size} bytes)")
    print()

    print("[Arq Configuration]")
    print(f"  Enable            : {fast_domain_config.arq.enable}")
    print(f"  Redis Host        : {fast_domain_config.arq.redis_host}")
    print(f"  Redis Port        : {fast_domain_config.arq.redis_port}")
    print(f"  Redis Database    : {fast_domain_config.arq.redis_database}")
    print(f"  Docker Start Wait : {fast_domain_config.arq.redis_docker_start_timeout}")
    print(f"  Redis Status      : {test_redis_connection()}")
    print()

    print("[Environment]")
    print(f"  EXEC_ENV          : {os.getenv('EXEC_ENV', 'dev')}")
    print(f"  CONFIG_HOOK       : {os.getenv('CONFIG_HOOK', 'Not set')}")
    print()

    print("=" * 60)


def main() -> int:
    try:
        display_info()
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
