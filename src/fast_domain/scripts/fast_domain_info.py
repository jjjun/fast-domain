"""Display fast-domain configuration information."""

from __future__ import annotations

import asyncio
import os
import sys

from fast_domain.config import config as fast_domain_config


async def _test_redis_connection() -> str:
    """Test Redis connectivity via arq pool."""
    if not fast_domain_config.arq.enable:
        return "✗ Not enabled"

    close_redis_pool = None
    try:
        from fast_domain.arq.dependencies import get_redis_pool, close_redis_pool

        pool = await get_redis_pool()
        pong = await asyncio.wait_for(pool.ping(), timeout=3)
        if pong in (b"PONG", "PONG", True):
            return "✓ Connected"
        return f"✗ Unexpected response: {pong}"
    except ImportError as exc:
        return f"✗ Missing arq: {str(exc)[:50]}"
    except Exception as exc:
        return f"✗ Failed: {str(exc)[:50]}"
    finally:
        if close_redis_pool is not None:
            try:
                await close_redis_pool()
            except Exception:
                pass


def test_redis_connection() -> str:
    """Run async Redis connectivity test."""
    try:
        return asyncio.run(_test_redis_connection())
    except RuntimeError as exc:
        return f"✗ Error: {str(exc)[:50]}"


def display_config() -> None:
    """Display fast-domain configuration information."""
    print("=" * 60)
    print("fast-domain Configuration Information")
    print("=" * 60)
    print()

    print("[Basic Paths]")
    print(f"  Root Path         : {fast_domain_config.root_path}")
    print(f"  Data Path         : {fast_domain_config.data_path}")
    print(
        "  Upload Path       : "
        f"{fast_domain_config.files.resolve_upload_path(fast_domain_config.data_path)}"
    )
    print(
        "  File Upload Root  : "
        f"{fast_domain_config.files.resolve_upload_kind_path(fast_domain_config.data_path, 'file')}"
    )
    print(
        "  Asset Upload Root : "
        f"{fast_domain_config.files.resolve_upload_kind_path(fast_domain_config.data_path, 'asset')}"
    )
    print(
        "  File Default Path : "
        f"{fast_domain_config.files.resolve_upload_group_path(fast_domain_config.data_path, upload_kind='file', group=fast_domain_config.files.default_group)}"
    )
    print(
        "  Asset Default Path: "
        f"{fast_domain_config.files.resolve_upload_group_path(fast_domain_config.data_path, upload_kind='asset', group=fast_domain_config.files.default_group)}"
    )
    print()

    print("[Arq Configuration]")
    print(f"  Enable                   : {fast_domain_config.arq.enable}")
    print(f"  Redis Host               : {fast_domain_config.arq.redis_host}")
    print(f"  Redis Port               : {fast_domain_config.arq.redis_port}")
    print(f"  Redis Database           : {fast_domain_config.arq.redis_database}")
    print(f"  Timeout                  : {fast_domain_config.arq.timeout}")
    connection_status = test_redis_connection()
    print(f"  Redis Connection Status  : {connection_status}")
    print()

    print("[Environment]")
    exec_env = os.getenv("EXEC_ENV", "dev")
    config_hook = os.getenv("CONFIG_HOOK", "Not set")
    print(f"  EXEC_ENV          : {exec_env}")
    print(f"  CONFIG_HOOK       : {config_hook}")
    print()

    print("=" * 60)


def main() -> int:
    """Main entry point for the script."""
    try:
        display_config()
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
