from __future__ import annotations

import subprocess
import sys

import httpcore
import pytest

from fast_domain.config import FastDomainConfig
from fast_domain.config import config as fast_domain_config
from fast_domain.config_hooks.egress import apply_egress_env_overrides
from fast_domain.egress.config import (
    EGRESS_PROFILE_ASSETS,
    EGRESS_PROFILE_AUTH,
    EgressProfile,
)
from fast_domain.egress.httpx_client import build_routed_httpx_client
from fast_domain.egress.subprocess_env import (
    build_subprocess_egress_env,
    build_subprocess_env,
)


def test_init_merges_legacy_assets_required_field_and_mirrors_it() -> None:
    config = FastDomainConfig(auto_create_dirs=False)
    config.assets.external_fetch_proxy_required = True
    config.egress.profiles["assets"] = EgressProfile(
        proxy_url="http://127.0.0.1:8888"
    )

    config.init()

    profile = config.egress.profiles["assets"]
    assert profile.proxy_url == "http://127.0.0.1:8888"
    assert profile.proxy_required is True
    assert config.assets.external_fetch_proxy_required is True


def test_init_rejects_unknown_egress_profile_name() -> None:
    config = FastDomainConfig(auto_create_dirs=False)
    config.egress.profiles["typo"] = EgressProfile()

    with pytest.raises(RuntimeError, match="unknown egress profile"):
        config.init()


def test_apply_egress_env_overrides_updates_both_profiles(monkeypatch) -> None:
    monkeypatch.setenv("FAST_DOMAIN_EGRESS_ASSETS_PROXY_URL", "http://assets:8888")
    monkeypatch.setenv("FAST_DOMAIN_EGRESS_ASSETS_PROXY_REQUIRED", "true")
    monkeypatch.setenv("FAST_DOMAIN_EGRESS_AUTH_PROXY_URL", "http://auth:8889")
    monkeypatch.setenv("FAST_DOMAIN_EGRESS_AUTH_PROXY_REQUIRED", "false")
    config = FastDomainConfig(auto_create_dirs=False)

    apply_egress_env_overrides(config)

    assert config.egress.profiles[EGRESS_PROFILE_ASSETS] == EgressProfile(
        proxy_url="http://assets:8888", proxy_required=True
    )
    assert config.egress.profiles[EGRESS_PROFILE_AUTH] == EgressProfile(
        proxy_url="http://auth:8889", proxy_required=False
    )


def test_apply_egress_env_overrides_ignores_other_config_objects(monkeypatch) -> None:
    monkeypatch.setenv("FAST_DOMAIN_EGRESS_ASSETS_PROXY_URL", "http://assets:8888")

    config = object()

    assert apply_egress_env_overrides(config) is None


def test_routed_client_does_not_use_http_proxy_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_AUTH,
        EgressProfile(),
    )

    with build_routed_httpx_client(profile=EGRESS_PROFILE_AUTH, timeout=1.0) as client:
        assert isinstance(client._transport._pool, httpcore.ConnectionPool)


def test_credentialed_proxy_reaches_routed_and_subprocess_paths(monkeypatch) -> None:
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_AUTH,
        EgressProfile(proxy_url="http://user:p%40ss@127.0.0.1:8888"),
    )

    with build_routed_httpx_client(profile=EGRESS_PROFILE_AUTH, timeout=1.0) as client:
        assert client._transport._pool._proxy_headers == [
            (b"Proxy-Authorization", b"Basic dXNlcjpwQHNz")
        ]

    environment = build_subprocess_egress_env(EGRESS_PROFILE_AUTH, base={})
    assert environment is not None
    assert environment["HTTP_PROXY"] == "http://user:p%40ss@127.0.0.1:8888"


def test_subprocess_egress_env_allowlists_the_parent_environment(monkeypatch) -> None:
    monkeypatch.setenv("FAST_DOMAIN_TEST_SECRET", "super-secret")
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_AUTH,
        EgressProfile(),
    )

    environment = build_subprocess_egress_env(EGRESS_PROFILE_AUTH)

    assert "FAST_DOMAIN_TEST_SECRET" not in environment
    assert "PATH" in environment


def test_subprocess_env_omits_secrets_and_proxy_settings_but_keeps_windows_keys():
    environment = build_subprocess_env(
        base={
            "PATH": r"C:\Windows\System32",
            "SYSTEMROOT": r"C:\Windows",
            "TEMP": r"C:\Temp",
            "FAST_DOMAIN_TEST_SECRET": "super-secret",
            "HTTP_PROXY": "http://proxy:8888",
            "NO_PROXY": "*",
        }
    )

    assert environment == {
        "PATH": r"C:\Windows\System32",
        "SYSTEMROOT": r"C:\Windows",
        "TEMP": r"C:\Temp",
    }


def test_subprocess_egress_env_carries_proxy_vars_without_the_full_base(
    monkeypatch,
) -> None:
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_AUTH,
        EgressProfile(proxy_url="http://user:p%40ss@127.0.0.1:8888"),
    )

    environment = build_subprocess_egress_env(
        EGRESS_PROFILE_AUTH, base={"FAST_DOMAIN_TEST_SECRET": "super-secret"}
    )

    assert "FAST_DOMAIN_TEST_SECRET" not in environment
    assert environment["HTTP_PROXY"] == "http://user:p%40ss@127.0.0.1:8888"


@pytest.mark.parametrize(
    ("key", "value"),
    [("NO_PROXY", "*"), ("no_proxy", ".youtube.com")],
)
def test_subprocess_egress_env_drops_no_proxy_when_proxy_is_resolved(
    monkeypatch, key, value
):
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_ASSETS,
        EgressProfile(proxy_url="http://assets:8888", proxy_required=True),
    )

    environment = build_subprocess_egress_env(
        EGRESS_PROFILE_ASSETS,
        base={key: value},
    )

    assert "NO_PROXY" not in environment
    assert "no_proxy" not in environment
    assert environment["HTTPS_PROXY"] == "http://assets:8888"


def test_subprocess_egress_env_extra_keys_passes_through_named_variables(
    monkeypatch,
) -> None:
    monkeypatch.setitem(
        fast_domain_config.egress.profiles,
        EGRESS_PROFILE_AUTH,
        EgressProfile(),
    )

    environment = build_subprocess_egress_env(
        EGRESS_PROFILE_AUTH,
        base={"FAST_DOMAIN_TEST_SECRET": "super-secret"},
        extra_keys=["FAST_DOMAIN_TEST_SECRET"],
    )

    assert environment["FAST_DOMAIN_TEST_SECRET"] == "super-secret"


def test_importing_auth_google_does_not_import_assets() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import fast_domain.auth.google; "
            "assert not any(name.startswith('fast_domain.assets') for name in sys.modules)",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
