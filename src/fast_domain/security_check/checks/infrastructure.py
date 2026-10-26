import ipaddress
import os

from fast_domain.assets.config import build_ytdlp_settings
from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

_KNOWN_EXEC_ENVS = {"dev", "test", "prod", "production"}
PO_TOKEN_PROVIDER_BASE_URL_LABEL = "PO Token provider base URL has no credentials"


def check_exec_env(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    """Report whether EXEC_ENV names a supported execution environment."""
    if (
        isinstance(ctx.exec_env, str)
        and ctx.exec_env.strip().lower() in _KNOWN_EXEC_ENVS
    ):
        return [pass_result("EXEC_ENV is a known value")]
    return [
        fail_result(
            "EXEC_ENV is a known value",
            f"current value: {ctx.exec_env!r}; expected dev, test, prod, or production.",
        )
    ]


def check_docker_auto_start_flags(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    results: list[SecurityCheckResult] = []
    if not fast_domain_config.arq.redis_docker_auto_start:
        results.append(pass_result("redis_docker_auto_start is False"))
    else:
        results.append(
            fail_result(
                "redis_docker_auto_start is False",
                "Production Redis must be managed by infrastructure.",
            )
        )

    if not fast_domain_config.db.postgres_docker_auto_start:
        results.append(pass_result("postgres_docker_auto_start is False"))
    else:
        results.append(
            fail_result(
                "postgres_docker_auto_start is False",
                "Production PostgreSQL must be managed by infrastructure.",
            )
        )
    return results


def check_docs_disabled(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    results: list[SecurityCheckResult] = []
    docs_checks = (
        ("Swagger UI (docs_url) is disabled", fast_domain_config.docs_url),
        ("ReDoc (redoc_url) is disabled", fast_domain_config.redoc_url),
        ("OpenAPI JSON (openapi_url) is disabled", fast_domain_config.openapi_url),
    )
    for label, value in docs_checks:
        if value is None:
            results.append(pass_result(label))
        else:
            results.append(fail_result(label, f"current value: {value!r}"))
    return results


def check_screenshot_flag(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    if not fast_domain_config.assets.screenshot_enabled:
        return [pass_result("screenshot_enabled is False")]
    return [
        warn_result(
            "screenshot_enabled is False",
            "Confirm production screenshot support is intentional.",
        )
    ]


def check_po_token_provider_base_url(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    """Fail when the enabled PO Token provider base URL carries credentials."""
    if not ctx.is_prod:
        return []
    assets = fast_domain_config.assets
    if not assets.youtube_download_po_token_provider_enabled:
        return [
            pass_result(PO_TOKEN_PROVIDER_BASE_URL_LABEL, "PO Token provider is disabled.")
        ]
    if build_ytdlp_settings(assets).po_token_provider_base_url_has_userinfo:
        # The detail never repeats the URL, which holds the credentials.
        return [
            fail_result(
                PO_TOKEN_PROVIDER_BASE_URL_LABEL,
                "assets.youtube_download_po_token_provider_base_url contains userinfo. "
                "yt-dlp would receive it on its command line, so downloads are refused. "
                "Use a URL without credentials and restrict access to the provider at "
                "the network level.",
            )
        ]
    return [pass_result(PO_TOKEN_PROVIDER_BASE_URL_LABEL)]


def _effective_uvicorn_forwarded_allow_ips() -> tuple[str, str]:
    """Return the trusted-proxy list fast_domain.run hands to uvicorn, and its source."""
    configured = fast_domain_config.uvicorn_forwarded_allow_ips
    if configured is not None:
        return configured, "config.uvicorn_forwarded_allow_ips"
    env_value = os.environ.get("FORWARDED_ALLOW_IPS")
    if env_value is not None:
        return env_value, "FORWARDED_ALLOW_IPS"
    return "127.0.0.1", "uvicorn default"


def _classify_forwarded_allow_ips(value: str) -> tuple[list[str], list[str]]:
    """Return the entries that trust every peer and the entries that do not parse.

    Reads the value the way uvicorn does: comma-separated, ``*`` always trusts,
    and every other entry is an IP address or CIDR network. A network with a
    zero-length prefix (``0.0.0.0/0``, ``::/0``) trusts every peer as well.
    """
    trust_all: list[str] = []
    unparseable: list[str] = []
    for entry in (item.strip() for item in value.split(",")):
        if not entry:
            continue
        if entry == "*":
            trust_all.append(entry)
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            unparseable.append(entry)
            continue
        if network.prefixlen == 0:
            trust_all.append(entry)
    return trust_all, unparseable


def check_sensitive_network_flags(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    config = fast_domain_config
    forwarded_header_checks = (
        (
            "csrf_trust_forwarded_origin is disabled",
            config.auth.csrf_trust_forwarded_origin,
            "A trusted proxy must replace, not append, Forwarded, "
            "X-Forwarded-Proto, and X-Forwarded-Host before forwarding requests.",
        ),
        (
            "login_rate_limit_trust_forwarded_for is disabled",
            config.auth.login_rate_limit_trust_forwarded_for,
            "X-Forwarded-For is then trusted from every peer that reaches the "
            "listener for login and registration rate limits, which bypasses "
            "uvicorn's forwarded_allow_ips peer check. Recommended: disable this "
            "flag and list the proxy addresses in FORWARDED_ALLOW_IPS or "
            "config.uvicorn_forwarded_allow_ips. If the flag is required, a trusted "
            "proxy must replace, not append, X-Forwarded-For; nginx "
            "$proxy_add_x_forwarded_for appends client input.",
        ),
    )
    results: list[SecurityCheckResult] = []
    for label, enabled, detail in forwarded_header_checks:
        if enabled:
            results.append(warn_result(label, detail))
        else:
            results.append(pass_result(label))

    forwarded_allow_ips, source = _effective_uvicorn_forwarded_allow_ips()
    trust_all, unparseable = _classify_forwarded_allow_ips(forwarded_allow_ips)
    forwarded_allow_ips_label = "uvicorn forwarded_allow_ips does not trust every peer"
    forwarded_allow_ips_value = (
        f"effective value: {forwarded_allow_ips!r} ({source}); covers only the "
        "fast_domain.run launch path"
    )
    warnings: list[str] = []
    if trust_all:
        warnings.append(
            f"Entry {', '.join(map(repr, trust_all))} makes uvicorn trust "
            "X-Forwarded-For from every peer, so any client that reaches the "
            "listener chooses its own client address. List only the proxy addresses."
        )
    if unparseable:
        warnings.append(
            f"Entry {', '.join(map(repr, unparseable))} is not an IP address or "
            "CIDR network, so uvicorn keeps it as a literal host string that never "
            "matches a TCP peer. Fix the entry or remove it."
        )
    if warnings:
        results.append(
            warn_result(
                forwarded_allow_ips_label,
                f"{forwarded_allow_ips_value}. {' '.join(warnings)}",
            )
        )
    else:
        results.append(pass_result(forwarded_allow_ips_label, forwarded_allow_ips_value))

    asset_label = "assets.external_fetch_allow_private_networks is disabled"
    if config.assets.external_fetch_allow_private_networks:
        results.append(
            warn_result(
                asset_label,
                "External asset fetches can access private network addresses; "
                "enable this only when intentional.",
            )
        )
    else:
        results.append(pass_result(asset_label))
    return results
