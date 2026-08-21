"""Environment overrides for asset egress settings."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from fast_domain.assets.config import AssetConfig
from fast_domain.config_hooks.assets import apply_asset_env_overrides


@dataclass
class _Root:
    assets: AssetConfig = field(default_factory=AssetConfig)


def test_proxy_url_is_applied(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_URL", "http://127.0.0.1:8888")
    root = _Root()
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_url == "http://127.0.0.1:8888"


def test_po_token_provider_overrides_are_applied(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED", "true")
    monkeypatch.setenv(
        "FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_BASE_URL", "http://127.0.0.1:5516"
    )
    root = _Root()

    apply_asset_env_overrides(root)

    assert root.assets.youtube_download_po_token_provider_enabled is True
    assert root.assets.youtube_download_po_token_provider_base_url == "http://127.0.0.1:5516"


def test_blank_proxy_url_does_not_clobber_a_hook_value(monkeypatch):
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_URL", "   ")
    root = _Root(assets=AssetConfig(external_fetch_proxy_url="http://hook:3128"))
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_url == "http://hook:3128"


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_proxy_required_truthy(monkeypatch, value):
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED", value)
    root = _Root()
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_required is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_proxy_required_falsy(monkeypatch, value):
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED", value)
    root = _Root(assets=AssetConfig(external_fetch_proxy_required=True))
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_required is False


@pytest.mark.parametrize("value", ["enabled", "y", "t", "ture", "required"])
def test_unrecognised_proxy_required_raises_instead_of_failing_open(monkeypatch, value):
    # Reading an unrecognised value as False would silently turn the
    # fail-closed switch off, which is the one direction that must never
    # happen by accident.
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED", value)
    root = _Root(assets=AssetConfig(external_fetch_proxy_required=True))
    with pytest.raises(ValueError, match="FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED"):
        apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_required is True


def test_unset_proxy_required_does_not_clobber_a_hook_value(monkeypatch):
    monkeypatch.delenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED", raising=False)
    root = _Root(assets=AssetConfig(external_fetch_proxy_required=True))
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_required is True


def test_proxy_overrides_still_apply_when_retention_is_unset(monkeypatch):
    # apply_asset_env_overrides returns early when the retention var is absent,
    # so the proxy overrides have to be read before that point.
    monkeypatch.delenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS", raising=False)
    monkeypatch.setenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_URL", "http://127.0.0.1:8888")
    root = _Root()
    apply_asset_env_overrides(root)
    assert root.assets.external_fetch_proxy_url == "http://127.0.0.1:8888"
