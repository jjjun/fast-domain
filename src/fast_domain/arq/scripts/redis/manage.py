"""Redis Docker environment management.

Usage:
    poetry run redis_start  # Start Redis
    poetry run redis_stop   # Stop Redis
    poetry run redis_remove # Remove Redis container
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
COMPOSE_FILE = SCRIPT_DIR / "docker-compose.yml"
CONTAINER_NAME = "fast_domain_redis"
DEFAULT_PORT = 6379


def start(max_retries: int = 30) -> None:
    """Start Redis container.

    Args:
        max_retries: Maximum retry count (seconds)
    """
    print("🐳 Starting Redis container...")

    try:
        subprocess.run(
            ["docker-compose", "-f", str(COMPOSE_FILE), "up", "-d"],
            check=True,
            cwd=str(SCRIPT_DIR),
        )
    except subprocess.CalledProcessError as exc:
        print(f"❌ Failed to start Redis: {exc}")
        sys.exit(1)
    except FileNotFoundError:
        print("❌ docker-compose command not found.")
        print("Please install Docker Desktop: https://www.docker.com/products/docker-desktop")
        sys.exit(1)

    print("⏳ Waiting for Redis to be ready...")

    try:
        wait_for_redis(max_retries=max_retries)
        print("✅ Redis is ready")
        print()
        print("Connection info:")
        print("  Host: localhost")
        print(f"  Port: {DEFAULT_PORT}")
    except TimeoutError as exc:
        print(f"❌ {exc}")
        print(f"Check logs: docker logs {CONTAINER_NAME}")
        sys.exit(1)


def stop() -> None:
    """Stop Redis container without removing it."""
    print("🛑 Stopping Redis container...")

    try:
        subprocess.run(
            ["docker-compose", "-f", str(COMPOSE_FILE), "stop"],
            check=True,
            cwd=str(SCRIPT_DIR),
        )
        print("✅ Redis stopped")
    except subprocess.CalledProcessError as exc:
        print(f"❌ Failed to stop Redis: {exc}")
        sys.exit(1)


def remove() -> None:
    """Remove Redis container and network."""
    print("🧹 Removing Redis container...")

    try:
        subprocess.run(
            ["docker-compose", "-f", str(COMPOSE_FILE), "down"],
            check=True,
            cwd=str(SCRIPT_DIR),
        )
        print("✅ Redis removed")
    except subprocess.CalledProcessError as exc:
        print(f"❌ Failed to remove Redis: {exc}")
        sys.exit(1)


def status() -> None:
    """Show Redis container status and connectivity."""
    print("🔍 Checking Redis status...")

    try:
        status_text = _get_container_status()
    except RuntimeError as exc:
        print(f"❌ {exc}")
        sys.exit(1)

    if not status_text:
        print("✗ Redis container is not running")
        return

    print(f"✓ Redis container status: {status_text}")

    ping_result = _ping_redis()
    if ping_result:
        print("✓ Redis ping: PONG")
    else:
        print("✗ Redis ping failed")


def wait_for_redis(max_retries: int = 30) -> None:
    """Wait for Redis to be ready.

    Args:
        max_retries: Maximum retry count (seconds)

    Raises:
        TimeoutError: Redis did not become ready in time
    """
    for attempt in range(max_retries):
        if _ping_redis():
            return

        if (attempt + 1) % 5 == 0:
            print(f"  Still waiting... ({attempt + 1}/{max_retries}s)")

        time.sleep(1)

    raise TimeoutError(f"Redis did not start within {max_retries} seconds")


def is_running() -> bool:
    """Return True if Redis container is running."""
    status_text = _get_container_status()
    return bool(status_text)


def _get_container_status() -> str:
    """Return raw docker status text for the Redis container."""
    try:
        result = subprocess.run(
            [
                "docker",
                "ps",
                "--filter",
                f"name={CONTAINER_NAME}",
                "--format",
                "{{.Status}}",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Failed to check Docker status: {exc}") from exc
    except FileNotFoundError as exc:
        raise RuntimeError(
            "docker command not found. Install Docker Desktop: "
            "https://www.docker.com/products/docker-desktop"
        ) from exc

    return result.stdout.strip()


def _ping_redis() -> bool:
    """Run redis-cli ping inside the container."""
    result = subprocess.run(
        ["docker", "exec", CONTAINER_NAME, "redis-cli", "ping"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        return False

    return result.stdout.strip().upper() == "PONG"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python manage.py [start|stop|remove|status]")
        sys.exit(1)

    command = sys.argv[1]
    if command == "start":
        start()
    elif command == "stop":
        stop()
    elif command == "remove":
        remove()
    elif command == "status":
        status()
    else:
        print(f"Unknown command: {command}")
        print("Usage: python manage.py [start|stop|remove|status]")
        sys.exit(1)
