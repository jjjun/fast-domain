"""Display fast-domain configuration information."""

from __future__ import annotations

import asyncio
import os
import re
import sys
from typing import Any

from fast_domain.config import config as fast_domain_config


def _mask_db_url(url: str) -> str:
    """Mask the password in a database URL.
    
    Args:
        url: Database URL (e.g., "postgresql://user:password@host:port/db")
        
    Returns:
        Masked URL (e.g., "postgresql://user:***@host:port/db")
    """
    # Replace password in URL pattern: scheme://user:password@host:port/db
    return re.sub(r'(://[^:]+:)[^@]+(@)', r'\1***\2', url)


def _get_repom_config() -> Any:
    """Get repom configuration if available.
    
    Returns:
        repom config object or None if repom is not available
    """
    try:
        from repom.config import config as repom_config
        return repom_config
    except ImportError:
        return None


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
    print(f"  Upload Path       : {fast_domain_config.upload_path}")
    print(f"  Upload General    : {fast_domain_config.upload_general_path}")
    print()

    # Display database configuration if repom is available
    repom_config = _get_repom_config()
    print("[Database Configuration]")
    if repom_config is not None:
        print(f"  DB Type           : {repom_config.db_type}")
        masked_url = _mask_db_url(repom_config.db_url)
        print(f"  DB URL            : {masked_url}")
    else:
        print("  DB Type           : N/A (repom not available)")
        print("  DB URL            : N/A (repom not available)")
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
