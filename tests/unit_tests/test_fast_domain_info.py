"""Unit tests for fast-domain info CLI.

Testing Guide: docs/guides/testing/README.md
- Mock-based fast unit tests
"""
from __future__ import annotations

from unittest.mock import MagicMock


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


def test_mask_db_url_masks_password():
    """_mask_db_url should hide password values."""
    from fast_domain.scripts import fast_domain_info

    url = "postgresql://user:secret@localhost:5432/app"
    assert fast_domain_info._mask_db_url(url) == "postgresql://user:***@localhost:5432/app"


def test_display_config_with_repom_config(monkeypatch, capsys):
    """display_config should show masked DB URL and redis status."""
    from fast_domain.scripts import fast_domain_info
    from fast_domain.config import config

    snapshot = _snapshot_arq_config()
    try:
        config.arq.enable = True
        config.arq.redis_host = "localhost"
        config.arq.redis_port = 6379  # Mock: 標準ポート
        config.arq.redis_database = 0
        config.arq.timeout = 10

        mock_repom = MagicMock()
        mock_repom.db_type = "postgresql"
        mock_repom.db_url = "postgresql://user:secret@localhost:5432/app"

        monkeypatch.setattr(fast_domain_info, "_get_repom_config", lambda: mock_repom)
        monkeypatch.setattr(fast_domain_info, "test_redis_connection", lambda: "✓ Connected")

        fast_domain_info.display_config()
        out = capsys.readouterr().out

        assert "[Database Configuration]" in out
        assert "postgresql://user:***@localhost:5432/app" in out
        assert "[Redis Connection Test]" in out
        assert "✓ Connected" in out
    finally:
        _restore_arq_config(snapshot)


def test_display_config_without_repom_config(monkeypatch, capsys):
    """display_config should handle missing repom config."""
    from fast_domain.scripts import fast_domain_info

    monkeypatch.setattr(fast_domain_info, "_get_repom_config", lambda: None)
    monkeypatch.setattr(fast_domain_info, "test_redis_connection", lambda: "✗ Not enabled")

    fast_domain_info.display_config()
    out = capsys.readouterr().out

    assert "N/A (repom not available)" in out
    assert "✗ Not enabled" in out
