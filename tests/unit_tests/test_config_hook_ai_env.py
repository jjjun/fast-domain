"""Environment overrides of the ai feature (``fast_domain.config_hooks.ai``)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fast_domain.ai.config import AiConfig, McpExternalAuthConfig
from fast_domain.auth.config import AuthConfig
from fast_domain.config_hooks.ai import (
    apply_ai_env_overrides,
    apply_ai_external_auth_env_overrides,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ENABLED = "FAST_DOMAIN_AI_ENABLED"
ISSUER = "FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER"
JWKS_URL = "FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL"
RESOURCE = "FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE"
SUBJECTS = "FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS"
REQUIRED_SCOPES = "FAST_DOMAIN_AI_EXTERNAL_AUTH_REQUIRED_SCOPES"
SCOPES_SUPPORTED = "FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED"
ALGORITHMS = "FAST_DOMAIN_AI_EXTERNAL_AUTH_ALGORITHMS"
CACHE_SECONDS = "FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_CACHE_SECONDS"
ALL_NAMES = (
    ENABLED,
    ISSUER,
    JWKS_URL,
    RESOURCE,
    SUBJECTS,
    REQUIRED_SCOPES,
    SCOPES_SUPPORTED,
    ALGORITHMS,
    CACHE_SECONDS,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ALL_NAMES:
        monkeypatch.delenv(name, raising=False)


def _config(external_auth: McpExternalAuthConfig | None = None) -> SimpleNamespace:
    return SimpleNamespace(ai=AiConfig(external_auth=external_auth))


def _set_required(monkeypatch) -> None:
    monkeypatch.setenv(ISSUER, "https://tenant.example.auth0.com/")
    monkeypatch.setenv(JWKS_URL, "https://tenant.example.auth0.com/.well-known/jwks.json")
    monkeypatch.setenv(RESOURCE, "https://dev.example.test/mcp")
    monkeypatch.setenv(SUBJECTS, "auth0|operator")


def _hook_bundle() -> McpExternalAuthConfig:
    return McpExternalAuthConfig(
        issuer="https://hook.example.test/",
        jwks_url="https://hook.example.test/jwks.json",
        resource="https://hook.example.test/mcp",
        allowed_subjects=["hook|subject"],
        required_scopes=["mcp:read"],
    )


# --- external auth bundle ---------------------------------------------------


def test_no_variable_leaves_external_auth_none():
    config = _config()

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth is None


def test_no_variable_leaves_a_hook_bundle_unchanged():
    bundle = _hook_bundle()
    config = _config(bundle)

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth is bundle
    assert bundle == _hook_bundle()


def test_required_variables_build_a_bundle_with_defaults(monkeypatch):
    _set_required(monkeypatch)
    config = _config()

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth == McpExternalAuthConfig(
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        resource="https://dev.example.test/mcp",
        allowed_subjects=["auth0|operator"],
    )


def test_partial_required_variables_create_a_bundle_that_fails_validation(monkeypatch):
    pytest.importorskip("mcp")
    from fast_domain.ai.api import validate_external_auth

    monkeypatch.setenv(ISSUER, "https://tenant.example.auth0.com/")
    config = _config()

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth is not None
    cfg = SimpleNamespace(auth=AuthConfig(), exec_env="test")
    with pytest.raises(RuntimeError) as excinfo:
        validate_external_auth(cfg, config.ai.external_auth)
    message = str(excinfo.value)
    assert "jwks_url" in message
    assert "resource" in message
    assert "allowed_subjects" in message


@pytest.mark.parametrize(
    ("name", "value"),
    [
        (REQUIRED_SCOPES, "mcp:read"),
        (SCOPES_SUPPORTED, "offline_access"),
        (ALGORITHMS, "RS256"),
        (CACHE_SECONDS, "600"),
    ],
)
def test_optional_variables_alone_never_create_a_bundle(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    config = _config()

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth is None


def test_optional_variables_change_only_their_fields_on_a_hook_bundle(monkeypatch):
    monkeypatch.setenv(REQUIRED_SCOPES, "mcp:write")
    monkeypatch.setenv(CACHE_SECONDS, "600")
    bundle = _hook_bundle()
    config = _config(bundle)

    apply_ai_external_auth_env_overrides(config)

    expected = _hook_bundle()
    expected.required_scopes = ["mcp:write"]
    expected.jwks_cache_seconds = 600
    assert config.ai.external_auth == expected
    assert config.ai.external_auth is not bundle
    assert bundle == _hook_bundle()


def test_a_required_variable_replaces_one_field_of_a_hook_bundle(monkeypatch):
    monkeypatch.setenv(SUBJECTS, "auth0|someone-else")
    bundle = _hook_bundle()
    config = _config(bundle)

    apply_ai_external_auth_env_overrides(config)

    expected = _hook_bundle()
    expected.allowed_subjects = ["auth0|someone-else"]
    assert config.ai.external_auth == expected
    assert bundle == _hook_bundle()


def test_string_values_are_used_verbatim(monkeypatch):
    monkeypatch.setenv(ISSUER, "https://Tenant.example.auth0.com/")
    config = _config()

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth.issuer == "https://Tenant.example.auth0.com/"


@pytest.mark.parametrize(
    ("name", "raw", "field", "expected"),
    [
        (SUBJECTS, "a|1, b|2 ,, c|3,", "allowed_subjects", ["a|1", "b|2", "c|3"]),
        (SUBJECTS, " , ", "allowed_subjects", []),
        (ALGORITHMS, "RS256, PS256,", "algorithms", ["RS256", "PS256"]),
        (REQUIRED_SCOPES, "mcp:read  mcp:write\topenid", "required_scopes", ["mcp:read", "mcp:write", "openid"]),
        (REQUIRED_SCOPES, "a,b c", "required_scopes", ["a,b", "c"]),
        (SCOPES_SUPPORTED, "offline_access openid", "scopes_supported", ["offline_access", "openid"]),
        (CACHE_SECONDS, "600", "jwks_cache_seconds", 600),
    ],
)
def test_value_parsing(monkeypatch, name, raw, field, expected):
    monkeypatch.setenv(name, raw)
    config = _config(_hook_bundle())

    apply_ai_external_auth_env_overrides(config)

    assert getattr(config.ai.external_auth, field) == expected


def test_invalid_cache_seconds_raises_naming_the_variable(monkeypatch):
    monkeypatch.setenv(CACHE_SECONDS, "soon")

    with pytest.raises(ValueError, match=CACHE_SECONDS):
        apply_ai_external_auth_env_overrides(_config(_hook_bundle()))


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_values_are_treated_as_unset(monkeypatch, value):
    for name in ALL_NAMES:
        monkeypatch.setenv(name, value)
    bundle = _hook_bundle()
    config = _config(bundle)
    config.ai.enable = True

    apply_ai_env_overrides(config)

    assert config.ai.external_auth is bundle
    assert config.ai.enable is True


def test_a_config_without_ai_is_left_alone(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv(ENABLED, "true")
    config = SimpleNamespace()

    apply_ai_external_auth_env_overrides(config)
    apply_ai_env_overrides(config)

    assert vars(config) == {}


# --- FAST_DOMAIN_AI_ENABLED -------------------------------------------------


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_enabled_truthy(monkeypatch, value):
    monkeypatch.setenv(ENABLED, value)
    config = _config()

    apply_ai_env_overrides(config)

    assert config.ai.enable is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_enabled_falsy(monkeypatch, value):
    monkeypatch.setenv(ENABLED, value)
    config = _config()
    config.ai.enable = True

    apply_ai_env_overrides(config)

    assert config.ai.enable is False


@pytest.mark.parametrize("value", ["enabled", "y", "2"])
def test_enabled_invalid_raises(monkeypatch, value):
    monkeypatch.setenv(ENABLED, value)

    with pytest.raises(ValueError, match=ENABLED):
        apply_ai_env_overrides(_config())


def test_enabled_unset_keeps_the_hook_value():
    config = _config()
    config.ai.enable = True

    apply_ai_env_overrides(config)

    assert config.ai.enable is True


def test_apply_ai_env_overrides_also_applies_the_bundle(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv(ENABLED, "true")
    config = _config()

    apply_ai_env_overrides(config)

    assert config.ai.enable is True
    assert config.ai.external_auth.resource == "https://dev.example.test/mcp"


def test_allow_in_production_has_no_variable(monkeypatch):
    _set_required(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_AI_ALLOW_IN_PRODUCTION", "true")
    config = _config()

    apply_ai_env_overrides(config)

    assert config.ai.allow_in_production is False


# --- the dev hook -----------------------------------------------------------


def test_hook_config_without_variables_keeps_the_mount_off():
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    config = hook_config(FastDomainConfig())

    assert config.ai.enable is False
    assert config.ai.external_auth is None


def test_hook_config_with_variables_enables_the_mount_and_sets_the_bundle(monkeypatch):
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _set_required(monkeypatch)
    monkeypatch.setenv(ENABLED, "true")
    monkeypatch.setenv(REQUIRED_SCOPES, "mcp:read")

    config = hook_config(FastDomainConfig())

    assert config.ai.enable is True
    assert config.ai.external_auth == McpExternalAuthConfig(
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        resource="https://dev.example.test/mcp",
        allowed_subjects=["auth0|operator"],
        required_scopes=["mcp:read"],
    )
    assert config.ai.allow_in_production is False


def test_hook_config_for_repom_ignores_the_variables(monkeypatch):
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _set_required(monkeypatch)
    monkeypatch.setenv(ENABLED, "true")

    config = hook_config(RepomConfig())

    assert not hasattr(config, "ai")


# --- import safety ----------------------------------------------------------


def _child_env(**extra: str) -> dict[str, str]:
    env = {
        **os.environ,
        "CONFIG_HOOK": "fast_domain.config_hook:hook_config",
        "EXEC_ENV": "test",
        "FAST_DOMAIN_AUTH_SECRET_KEY": "test-auth-secret-key-with-at-least-32-bytes",
    }
    for name in ALL_NAMES:
        env.pop(name, None)
    env.update(extra)
    return env


def _run_child(code: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_importing_the_hook_does_not_import_mcp_or_the_ai_feature():
    code = (
        "import sys; import repom; import fast_domain.config_hook; "
        "loaded = [m for m in sys.modules if m == 'mcp' or m.startswith('mcp.') "
        "or m == 'fast_domain.ai' or m.startswith('fast_domain.ai.')]; "
        "assert not loaded, loaded"
    )

    result = _run_child(code, _child_env())

    assert result.returncode == 0, result.stderr


def test_variables_apply_while_the_config_module_loads_the_hook():
    # The helper imports McpExternalAuthConfig lazily, while fast_domain.config
    # is still being built. This guards that path against an import cycle.
    code = (
        "import repom; from fast_domain.config import config; "
        "assert config.ai.enable is True; "
        "assert config.ai.external_auth.issuer == 'https://tenant.example.auth0.com/'; "
        "assert config.ai.external_auth.allowed_subjects == ['auth0|operator']"
    )
    env = _child_env(
        **{
            ENABLED: "true",
            ISSUER: "https://tenant.example.auth0.com/",
            JWKS_URL: "https://tenant.example.auth0.com/.well-known/jwks.json",
            RESOURCE: "https://dev.example.test/mcp",
            SUBJECTS: "auth0|operator",
        }
    )

    result = _run_child(code, env)

    assert result.returncode == 0, result.stderr
    assert "ConfigHookLoadError" not in result.stderr
