"""Unit tests for Redis Docker management.

Testing Guide: docs/guides/testing/README.md
- Mock-based fast unit tests
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from fast_domain.arq.scripts.redis import manage


def test_start_invokes_docker_compose_and_wait():
    """start() should call docker-compose and wait_for_redis."""
    with patch("fast_domain.arq.scripts.redis.manage.subprocess.run") as mock_run:
        with patch("fast_domain.arq.scripts.redis.manage.wait_for_redis") as mock_wait:
            mock_run.return_value = MagicMock(returncode=0)

            manage.start(max_retries=12)

            mock_run.assert_called_once()
            args = mock_run.call_args[0][0]
            assert args[:3] == ["docker-compose", "-f", str(manage.COMPOSE_FILE)]
            assert args[3:] == ["up", "-d"]
            mock_wait.assert_called_once_with(max_retries=12)


def test_start_raises_when_docker_compose_missing():
    """start() should exit when docker-compose is missing."""
    with patch(
        "fast_domain.arq.scripts.redis.manage.subprocess.run",
        side_effect=FileNotFoundError,
    ):
        with pytest.raises(SystemExit):
            manage.start()


def test_stop_invokes_docker_compose_stop():
    """stop() should call docker-compose stop."""
    with patch("fast_domain.arq.scripts.redis.manage.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)

        manage.stop()

        args = mock_run.call_args[0][0]
        assert args[:3] == ["docker-compose", "-f", str(manage.COMPOSE_FILE)]
        assert args[3:] == ["stop"]


def test_remove_invokes_docker_compose_down():
    """remove() should call docker-compose down."""
    with patch("fast_domain.arq.scripts.redis.manage.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)

        manage.remove()

        args = mock_run.call_args[0][0]
        assert args[:3] == ["docker-compose", "-f", str(manage.COMPOSE_FILE)]
        assert args[3:] == ["down"]


def test_status_reports_not_running(capsys):
    """status() should report when container is not running."""
    with patch("fast_domain.arq.scripts.redis.manage._get_container_status", return_value=""):
        manage.status()

    out = capsys.readouterr().out
    assert "Redis container is not running" in out


def test_status_reports_running_and_ping_ok(capsys):
    """status() should report running container and ping result."""
    with patch(
        "fast_domain.arq.scripts.redis.manage._get_container_status",
        return_value="Up 5 seconds (healthy)",
    ):
        with patch("fast_domain.arq.scripts.redis.manage._ping_redis", return_value=True):
            manage.status()

    out = capsys.readouterr().out
    assert "Redis container status" in out
    assert "Redis ping: PONG" in out


def test_status_raises_on_docker_error():
    """status() should exit when docker status fails."""
    with patch(
        "fast_domain.arq.scripts.redis.manage._get_container_status",
        side_effect=RuntimeError("docker missing"),
    ):
        with pytest.raises(SystemExit):
            manage.status()


def test_wait_for_redis_timeout():
    """wait_for_redis() should raise on timeout."""
    with patch("fast_domain.arq.scripts.redis.manage._ping_redis", return_value=False):
        with patch("fast_domain.arq.scripts.redis.manage.time.sleep"):
            with pytest.raises(TimeoutError):
                manage.wait_for_redis(max_retries=2)


def test_is_running_uses_container_status():
    """is_running() should return True when status text exists."""
    with patch("fast_domain.arq.scripts.redis.manage._get_container_status", return_value="Up"):
        assert manage.is_running() is True

    with patch("fast_domain.arq.scripts.redis.manage._get_container_status", return_value=""):
        assert manage.is_running() is False


def test_get_container_status_handles_missing_docker():
    """_get_container_status() should raise RuntimeError on missing docker."""
    with patch(
        "fast_domain.arq.scripts.redis.manage.subprocess.run",
        side_effect=FileNotFoundError,
    ):
        with pytest.raises(RuntimeError, match="docker command not found"):
            manage._get_container_status()
