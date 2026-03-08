"""Unit tests for fast-domain info CLI.

Testing Guide: docs/guides/testing/README.md
- Mock-based fast unit tests
"""
from __future__ import annotations


def _snapshot_arq_config():
    from fast_domain.config import config

    return {
        "enable": config.arq.enable,
        "redis_host": config.arq.redis_host,
        "redis_port": config.arq.redis_port,
        "redis_database": config.arq.redis_database,
        "timeout": config.arq.timeout,
    }


def _restore_arq_config(snapshot):
    from fast_domain.config import config

    config.arq.enable = snapshot["enable"]
    config.arq.redis_host = snapshot["redis_host"]
    config.arq.redis_port = snapshot["redis_port"]
    config.arq.redis_database = snapshot["redis_database"]
    config.arq.timeout = snapshot["timeout"]


def test_display_config_with_arq_enabled(monkeypatch, capsys):
    """display_config should show Arq configuration and redis connection status."""
    from fast_domain.scripts import fast_domain_info
    from fast_domain.config import config

    snapshot = _snapshot_arq_config()
    try:
        config.arq.enable = True
        config.arq.redis_host = "localhost"
        config.arq.redis_port = 6379
        config.arq.redis_database = 0
        config.arq.timeout = 10

        monkeypatch.setattr(fast_domain_info, "test_redis_connection", lambda: "✓ Connected")

        fast_domain_info.display_config()
        out = capsys.readouterr().out

        assert "[Arq Configuration]" in out
        assert "Enable                   : True" in out
        assert "Redis Host               : localhost" in out
        assert "Redis Port               : 6379" in out
        assert "Redis Connection Status  : ✓ Connected" in out
        assert "[Environment]" in out
    finally:
        _restore_arq_config(snapshot)


def test_display_config_with_arq_disabled(monkeypatch, capsys):
    """display_config should handle Arq disabled."""
    from fast_domain.scripts import fast_domain_info
    from fast_domain.config import config

    snapshot = _snapshot_arq_config()
    try:
        config.arq.enable = False

        monkeypatch.setattr(fast_domain_info, "test_redis_connection", lambda: "✗ Not enabled")

        fast_domain_info.display_config()
        out = capsys.readouterr().out

        assert "[Arq Configuration]" in out
        assert "Enable                   : False" in out
        assert "Redis Connection Status  : ✗ Not enabled" in out
    finally:
        _restore_arq_config(snapshot)
