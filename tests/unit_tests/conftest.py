import socket

import pytest


@pytest.fixture(autouse=True)
def _pin_youtube_po_token_provider_disabled(monkeypatch):
    """Pin the PO Token provider setting so unit tests do not inherit it from
    the developer's environment.

    Note:
    - `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED` reaches
      `config.assets.youtube_download_po_token_provider_enabled` via
      `apply_asset_env_overrides` (config_hooks/assets.py) before tests run.
    - Unit tests that assert plain command shapes or base tool lists were
      written assuming the setting is off; when a developer's `.env` enables
      it, those tests fail for reasons unrelated to their change.
    - Tests that mean to exercise the enabled path still call
      `monkeypatch.setattr(config.assets, "youtube_download_po_token_provider_enabled", True)`
      themselves, which overrides this baseline.
    """
    from fast_domain.config import config

    monkeypatch.setattr(
        config.assets, "youtube_download_po_token_provider_enabled", False
    )

    yield


@pytest.fixture
def fake_public_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
