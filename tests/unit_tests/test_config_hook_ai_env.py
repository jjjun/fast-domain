"""Environment overrides of the ai feature (``fast_domain.config_hooks.ai``)."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fast_domain.ai.config import AiConfig, McpExternalAuthConfig, McpMount
from fast_domain.auth.config import AuthConfig
from fast_domain.config_hooks.ai import (
    apply_ai_env_overrides,
    apply_ai_external_auth_env_overrides,
    apply_ai_mount_env_overrides,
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
MOUNT_PREFIX = "FAST_DOMAIN_AI_MOUNT_"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ALL_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in [name for name in os.environ if name.startswith(MOUNT_PREFIX)]:
        monkeypatch.delenv(name)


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


# --- per-mount external auth ------------------------------------------------


def _mount_var(token: str, suffix: str) -> str:
    return f"{MOUNT_PREFIX}{token}_EXTERNAL_AUTH_{suffix}"


def _mount(name: str, external_auth: McpExternalAuthConfig | None = None) -> McpMount:
    return McpMount(
        name=name,
        path=f"/stores/{name}/mcp",
        app_factory="tests.fixtures.ai_mount_factories:create_mcpserver_mount",
        external_auth=external_auth,
        params={"store": name},
    )


def _mount_config(
    *mounts: McpMount, external_auth: McpExternalAuthConfig | None = None
) -> SimpleNamespace:
    config = _config(external_auth)
    config.ai.mounts = list(mounts)
    return config


def test_a_mount_variable_overrides_that_mount_only(monkeypatch):
    default_bundle = _hook_bundle()
    shop_a = _mount("shop-a", _hook_bundle())
    shop_b = _mount("shop-b", _hook_bundle())
    config = _mount_config(shop_a, shop_b, external_auth=default_bundle)
    monkeypatch.setenv(_mount_var("SHOP_A", "ALLOWED_SUBJECTS"), "auth0|a1, auth0|a2")

    apply_ai_mount_env_overrides(config)

    expected = _hook_bundle()
    expected.allowed_subjects = ["auth0|a1", "auth0|a2"]
    assert config.ai.mounts == [replace(shop_a, external_auth=expected), shop_b]
    assert config.ai.mounts[1] is shop_b
    assert config.ai.external_auth is default_bundle
    assert default_bundle == _hook_bundle()
    # The mount and the bundle the hook set are copied, not mutated.
    assert shop_a.external_auth == _hook_bundle()


def test_without_mount_variables_nothing_changes_whatever_the_names_are():
    bundle = _hook_bundle()
    mounts = [_mount("shop-a", bundle), _mount("shop_a"), _mount("")]
    config = _mount_config(*mounts)
    declared = config.ai.mounts

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts is declared
    assert config.ai.mounts[0] is mounts[0]
    assert mounts[0].external_auth is bundle
    assert config.ai.external_auth is None


@pytest.mark.parametrize(
    ("suffix", "raw", "field", "expected"),
    [
        ("ISSUER", "https://Idp.example.test/", "issuer", "https://Idp.example.test/"),
        ("JWKS_URL", "https://idp.example.test/k.json", "jwks_url", "https://idp.example.test/k.json"),
        ("RESOURCE", "https://api.example.test/mcp", "resource", "https://api.example.test/mcp"),
        ("ALLOWED_SUBJECTS", "a|1, b|2 ,, c|3,", "allowed_subjects", ["a|1", "b|2", "c|3"]),
        ("REQUIRED_SCOPES", "mcp:read  mcp:write\topenid", "required_scopes", ["mcp:read", "mcp:write", "openid"]),
        ("REQUIRED_SCOPES", "a,b c", "required_scopes", ["a,b", "c"]),
        ("SCOPES_SUPPORTED", "offline_access openid", "scopes_supported", ["offline_access", "openid"]),
        ("ALGORITHMS", "RS256, PS256,", "algorithms", ["RS256", "PS256"]),
        ("JWKS_CACHE_SECONDS", "600", "jwks_cache_seconds", 600),
    ],
)
def test_mount_value_parsing_matches_the_default_mount(monkeypatch, suffix, raw, field, expected):
    monkeypatch.setenv(_mount_var("SHOP_A", suffix), raw)
    config = _mount_config(_mount("shop-a", _hook_bundle()))

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0].external_auth == replace(_hook_bundle(), **{field: expected})


def test_required_mount_variables_build_a_bundle_with_defaults(monkeypatch):
    monkeypatch.setenv(_mount_var("SHOP_A", "ISSUER"), "https://tenant.example.auth0.com/")
    monkeypatch.setenv(
        _mount_var("SHOP_A", "JWKS_URL"), "https://tenant.example.auth0.com/.well-known/jwks.json"
    )
    monkeypatch.setenv(_mount_var("SHOP_A", "RESOURCE"), "https://api.example.test/stores/shop-a/mcp")
    monkeypatch.setenv(_mount_var("SHOP_A", "ALLOWED_SUBJECTS"), "auth0|operator")
    config = _mount_config(_mount("shop-a"))

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0].external_auth == McpExternalAuthConfig(
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        resource="https://api.example.test/stores/shop-a/mcp",
        allowed_subjects=["auth0|operator"],
    )
    assert config.ai.external_auth is None


@pytest.mark.parametrize(
    ("suffix", "value"),
    [
        ("REQUIRED_SCOPES", "mcp:read"),
        ("SCOPES_SUPPORTED", "offline_access"),
        ("ALGORITHMS", "RS256"),
        ("JWKS_CACHE_SECONDS", "600"),
    ],
)
def test_optional_mount_variables_alone_never_create_a_bundle(monkeypatch, suffix, value):
    monkeypatch.setenv(_mount_var("SHOP_A", suffix), value)
    config = _mount_config(_mount("shop-a"))

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0].external_auth is None


def test_complete_mount_variables_pass_startup_validation(monkeypatch):
    pytest.importorskip("mcp")
    from fast_domain.ai.api.mount_validation import validate_mounts

    for token, store in (("SHOP_A", "shop-a"), ("SHOP_B", "shop-b")):
        monkeypatch.setenv(_mount_var(token, "ISSUER"), "https://tenant.example.auth0.com/")
        monkeypatch.setenv(
            _mount_var(token, "JWKS_URL"), "https://tenant.example.auth0.com/.well-known/jwks.json"
        )
        monkeypatch.setenv(_mount_var(token, "RESOURCE"), f"https://api.example.test/stores/{store}/mcp")
        monkeypatch.setenv(_mount_var(token, "ALLOWED_SUBJECTS"), f"auth0|{store}")
    config = _mount_config(_mount("shop-a"), _mount("shop-b"))

    apply_ai_mount_env_overrides(config)

    cfg = SimpleNamespace(auth=AuthConfig(), exec_env="test", ai=config.ai)
    validate_mounts(cfg)
    assert [mount.external_auth.allowed_subjects for mount in config.ai.mounts] == [
        ["auth0|shop-a"],
        ["auth0|shop-b"],
    ]


def test_partial_mount_variables_fail_startup_validation(monkeypatch):
    pytest.importorskip("mcp")
    from fast_domain.ai.api.mount_validation import validate_mounts

    monkeypatch.setenv(_mount_var("SHOP_A", "ISSUER"), "https://tenant.example.auth0.com/")
    config = _mount_config(_mount("shop-a"))

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0].external_auth is not None
    cfg = SimpleNamespace(auth=AuthConfig(), exec_env="test", ai=config.ai)
    with pytest.raises(RuntimeError) as excinfo:
        validate_mounts(cfg)
    message = str(excinfo.value)
    assert "jwks_url" in message
    assert "resource" in message
    assert "allowed_subjects" in message


@pytest.mark.parametrize(
    ("name", "token"),
    [
        ("shop-a", "SHOP_A"),
        ("Shop.B", "SHOP_B"),
        ("shop_1", "SHOP_1"),
        ("a b", "A_B"),
        ("---", "___"),
    ],
)
def test_the_token_is_the_upper_case_name_with_other_characters_replaced(monkeypatch, name, token):
    monkeypatch.setenv(_mount_var(token, "REQUIRED_SCOPES"), "mcp:read")
    config = _mount_config(_mount(name, _hook_bundle()))

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0].external_auth.required_scopes == ["mcp:read"]


def test_a_name_that_is_a_prefix_of_another_name_does_not_receive_its_variables(monkeypatch):
    shop = _mount("shop", _hook_bundle())
    shop_a = _mount("shop-a", _hook_bundle())
    config = _mount_config(shop, shop_a)
    monkeypatch.setenv(_mount_var("SHOP_A", "REQUIRED_SCOPES"), "mcp:write")

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0] is shop
    assert config.ai.mounts[1].external_auth.required_scopes == ["mcp:write"]


def test_two_mounts_with_the_same_token_raise_naming_both(monkeypatch):
    monkeypatch.setenv(_mount_var("SHOP_A", "ISSUER"), "https://idp.example.test/")
    config = _mount_config(_mount("shop-a"), _mount("shop_a"))

    with pytest.raises(ValueError) as excinfo:
        apply_ai_mount_env_overrides(config)

    message = str(excinfo.value)
    assert "shop-a" in message
    assert "shop_a" in message
    assert "SHOP_A" in message


def test_a_name_with_an_empty_token_raises_naming_the_mount(monkeypatch):
    monkeypatch.setenv(_mount_var("SHOP_A", "ISSUER"), "https://idp.example.test/")
    config = _mount_config(_mount("shop-a"), _mount(""))

    with pytest.raises(ValueError, match="empty environment token") as excinfo:
        apply_ai_mount_env_overrides(config)

    assert "['']" in str(excinfo.value)


def test_a_variable_for_an_undeclared_mount_raises_naming_it(monkeypatch):
    name = _mount_var("SHOP_C", "ISSUER")
    monkeypatch.setenv(name, "https://idp.example.test/")
    monkeypatch.setenv(_mount_var("SHOP_A", "REQUIRED_SCOPES"), "mcp:read")
    shop_a = _mount("shop-a", _hook_bundle())
    config = _mount_config(shop_a, _mount("shop-b"))
    declared = config.ai.mounts

    with pytest.raises(ValueError) as excinfo:
        apply_ai_mount_env_overrides(config)

    message = str(excinfo.value)
    assert name in message
    assert "SHOP_A" in message
    assert "SHOP_B" in message
    # Nothing was applied before the error.
    assert config.ai.mounts is declared
    assert shop_a.external_auth == _hook_bundle()


def test_the_environment_never_creates_a_mount(monkeypatch):
    name = _mount_var("SHOP_A", "ISSUER")
    monkeypatch.setenv(name, "https://idp.example.test/")
    config = _mount_config()

    with pytest.raises(ValueError, match=name) as excinfo:
        apply_ai_mount_env_overrides(config)

    assert "none" in str(excinfo.value)
    assert config.ai.mounts == []


@pytest.mark.parametrize(
    "name",
    [
        f"{MOUNT_PREFIX}SHOP_A_ALLOW_IN_PRODUCTION",
        f"{MOUNT_PREFIX}SHOP_A_ACCEPT_ADMIN_TOKENS",
        f"{MOUNT_PREFIX}SHOP_A_PATH",
        f"{MOUNT_PREFIX}SHOP_A_EXTERNAL_AUTH_ISUER",
    ],
)
def test_a_variable_without_a_matching_field_raises_naming_it(monkeypatch, name):
    monkeypatch.setenv(name, "false")
    shop_a = _mount("shop-a", _hook_bundle())
    config = _mount_config(shop_a)

    with pytest.raises(ValueError, match=name):
        apply_ai_mount_env_overrides(config)

    assert config.ai.mounts[0] is shop_a
    assert shop_a.accept_admin_tokens is True


def test_invalid_mount_cache_seconds_raises_naming_the_full_variable(monkeypatch):
    name = _mount_var("SHOP_A", "JWKS_CACHE_SECONDS")
    monkeypatch.setenv(name, "soon")

    with pytest.raises(ValueError, match=name):
        apply_ai_mount_env_overrides(_mount_config(_mount("shop-a", _hook_bundle())))


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_mount_variables_are_treated_as_unset(monkeypatch, value):
    monkeypatch.setenv(_mount_var("SHOP_A", "ALLOWED_SUBJECTS"), value)
    # A blank variable of an undeclared mount is no typo to report, and it does
    # not make the colliding names below an error.
    monkeypatch.setenv(_mount_var("SHOP_C", "ISSUER"), value)
    config = _mount_config(_mount("shop-a", _hook_bundle()), _mount("shop_a"))
    declared = config.ai.mounts

    apply_ai_mount_env_overrides(config)

    assert config.ai.mounts is declared


def test_a_config_without_ai_is_left_alone_by_the_mount_helper(monkeypatch):
    monkeypatch.setenv(_mount_var("SHOP_A", "ISSUER"), "https://idp.example.test/")
    config = SimpleNamespace()

    apply_ai_mount_env_overrides(config)

    assert vars(config) == {}


def test_default_and_mount_variables_apply_independently(monkeypatch):
    monkeypatch.setenv(SUBJECTS, "auth0|default")
    monkeypatch.setenv(_mount_var("SHOP_A", "ALLOWED_SUBJECTS"), "auth0|shop")
    config = _mount_config(_mount("shop-a", _hook_bundle()), external_auth=_hook_bundle())

    apply_ai_external_auth_env_overrides(config)

    assert config.ai.external_auth.allowed_subjects == ["auth0|default"]
    assert config.ai.mounts[0].external_auth == _hook_bundle()

    apply_ai_mount_env_overrides(config)

    assert config.ai.external_auth.allowed_subjects == ["auth0|default"]
    assert config.ai.mounts[0].external_auth.allowed_subjects == ["auth0|shop"]


def test_apply_ai_env_overrides_ignores_mount_variables(monkeypatch):
    # fast_domain.config_hook calls apply_ai_env_overrides in the fast-domain
    # checkout, where no mount is declared: a variable meant for another
    # project's mounts must not fail the import of fast_domain.config.
    monkeypatch.setenv(_mount_var("SHOP_C", "ISSUER"), "https://idp.example.test/")
    monkeypatch.setenv(_mount_var("SHOP_A", "ALLOWED_SUBJECTS"), "auth0|shop")
    shop_a = _mount("shop-a", _hook_bundle())
    config = _mount_config(shop_a)
    declared = config.ai.mounts

    apply_ai_env_overrides(config)

    assert config.ai.mounts is declared
    assert config.ai.mounts[0] is shop_a
    assert shop_a.external_auth == _hook_bundle()
    assert config.ai.external_auth is None


# --- the dev hook -----------------------------------------------------------


def test_hook_config_ignores_mount_variables(monkeypatch):
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    monkeypatch.setenv(_mount_var("SHOP_C", "ISSUER"), "https://idp.example.test/")

    config = hook_config(FastDomainConfig())

    assert config.ai.mounts == []
    assert config.ai.external_auth is None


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
