"""Display fast-domain configuration information."""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Optional

from fast_domain.config import config as fast_domain_config


def _mask_db_url(db_url: str) -> str:
    """Mask password in database URL if present."""
    if '@' not in db_url or '://' not in db_url:
        return db_url

    scheme, rest = db_url.split('://', 1)
    if '@' not in rest:
        return db_url

    credentials, host_part = rest.split('@', 1)
    if ':' not in credentials:
        return db_url

    user, _ = credentials.split(':', 1)
    return f"{scheme}://{user}:***@{host_part}"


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


def _get_repom_config() -> Optional[object]:
    """Load repom config if available."""
    try:
        from repom.config import config as repom_config
    except ImportError:
        return None
    return repom_config


def display_config() -> None:
    """Display fast-domain configuration information."""
    print("=" * 60)
    print("fast-domain Configuration Information")
    print("=" * 60)
    print()

    print("[Basic Paths]")
    print(f"  Root Path         : {fast_domain_config.root_path}")
    print(f"  Data Path         : {fast_domain_config.data_path}")
    print(f"  Upload Path       : {fast_domain_config.upload_path}")
    print(f"  Upload General    : {fast_domain_config.upload_general_path}")
    print()

    print("[Database Configuration]")
    repom_config = _get_repom_config()
    if repom_config is None:
        print("  Type              : N/A (repom not available)")
        print("  URL               : N/A")
    else:
        print(f"  Type              : {repom_config.db_type}")
        db_url_display = _mask_db_url(str(repom_config.db_url))
        print(f"  URL               : {db_url_display}")
    print()

    print("[Arq Configuration]")
    print(f"  Enable            : {fast_domain_config.arq.enable}")
    print(f"  Redis Host        : {fast_domain_config.arq.redis_host}")
    print(f"  Redis Port        : {fast_domain_config.arq.redis_port}")
    print(f"  Redis Database    : {fast_domain_config.arq.redis_database}")
    print(f"  Timeout           : {fast_domain_config.arq.timeout}")
    print()

    print("[Redis Connection Test]")
    connection_status = test_redis_connection()
    print(f"  Status            : {connection_status}")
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
