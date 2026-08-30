import os
from dataclasses import dataclass

from fast_domain.runtime_env import FALSE_VALUES as _FALSY
from fast_domain.runtime_env import TRUE_VALUES as _TRUTHY


def apply_asset_env_overrides(config: dataclass) -> None:
    """Apply opt-in asset runtime overrides from environment variables."""
    if not hasattr(config, "assets"):
        return

    youtube_api_key = os.getenv("FAST_DOMAIN_YOUTUBE_API_KEY")
    if youtube_api_key:
        config.assets.youtube_api_key = youtube_api_key

    po_token_provider_enabled = os.getenv("FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED")
    if po_token_provider_enabled is not None and po_token_provider_enabled.strip():
        value = po_token_provider_enabled.strip().lower()
        if value not in _TRUTHY and value not in _FALSY:
            raise ValueError(
                "FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED must be one of "
                f"{sorted(_TRUTHY | _FALSY)}"
            )
        config.assets.youtube_download_po_token_provider_enabled = value in _TRUTHY

    po_token_provider_base_url = os.getenv("FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_BASE_URL")
    if po_token_provider_base_url and po_token_provider_base_url.strip():
        config.assets.youtube_download_po_token_provider_base_url = (
            po_token_provider_base_url.strip()
        )

    proxy_url = os.getenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_URL")
    if proxy_url and proxy_url.strip():
        config.assets.external_fetch_proxy_url = proxy_url.strip()

    raw_proxy_required = os.getenv("FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED")
    if raw_proxy_required is not None and raw_proxy_required.strip():
        value = raw_proxy_required.strip().lower()
        # Never infer False from an unrecognized value: this is a fail-closed
        # switch, and silently reading "enabled" as off would turn it back on.
        if value not in _TRUTHY and value not in _FALSY:
            raise ValueError(
                "FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED must be one of "
                f"{sorted(_TRUTHY | _FALSY)}"
            )
        config.assets.external_fetch_proxy_required = value in _TRUTHY

    raw_retention_days = os.getenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS")
    if raw_retention_days is None:
        return

    try:
        retention_days = int(raw_retention_days)
    except ValueError as exc:
        raise ValueError(
            "FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS must be an integer"
        ) from exc
    if retention_days < 0:
        raise ValueError(
            "FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS must be greater than or equal to 0"
        )
    config.assets.purge_retention_days = retention_days
