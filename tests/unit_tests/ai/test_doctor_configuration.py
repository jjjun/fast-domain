"""``ai.doctor``: the configuration checks (HTTP mocked)."""

from __future__ import annotations

import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.api.protected_resource import public_paths
from fast_domain.ai.config import McpExternalAuthConfig
from tests.fixtures.ai_doctor import (
    BASE_URL,
    ISSUER,
    JWKS_URL,
    METADATA_PATH,
    RESOURCE,
    World,
    full_run,
    healthy_idp,
    make_config,
    named,
    one,
    run,
)

# --- external_auth, production ---------------------------------------------------


def test_external_auth_present_fails_when_it_is_missing_and_nothing_is_requested():
    idp, probe = World(), World()

    diagnostics = run(make_config(external_auth=None), idp, probe=probe, base_url=BASE_URL)

    assert one(diagnostics, "external_auth present").level == "fail"
    skipped = one(diagnostics, "idp")
    assert skipped.level == "warn"
    assert "skipped" in skipped.message
    assert idp.requests == [] and probe.requests == []


def test_external_auth_present_is_ok_when_it_is_set():
    diagnostics = full_run()

    assert one(diagnostics, "external_auth present").level == "ok"
    assert one(diagnostics, "external_auth config").level == "ok"


def test_invalid_config_reports_one_line_per_problem_and_skips_the_idp_checks():
    bundle = McpExternalAuthConfig(
        issuer="http://tenant.example.auth0.com/",
        jwks_url=JWKS_URL,
        resource="https://dev.example.test",
        allowed_subjects=[],
    )
    config = make_config(external_auth=bundle)
    expected = bundle.validate(auth_issuer="fast_domain-api", allow_http_loopback=True)
    idp, probe = World(), World()

    diagnostics = run(config, idp, probe=probe, base_url=BASE_URL)

    lines = named(diagnostics, "external_auth config")
    assert len(expected) >= 3
    assert [line.message for line in lines] == expected
    assert {line.level for line in lines} == {"fail"}
    assert one(diagnostics, "idp").level == "warn"
    assert named(diagnostics, "idp discovery") == []
    assert idp.requests == [] and probe.requests == []


@pytest.mark.parametrize(
    ("exec_env", "allow", "level"),
    [
        ("prod", False, "warn"),
        ("prod", True, "ok"),
        ("dev", False, "ok"),
    ],
)
def test_production_opt_in(exec_env, allow, level):
    config = make_config(exec_env=exec_env, allow_in_production=allow)

    diagnostics = run(config, healthy_idp())

    assert one(diagnostics, "production opt-in").level == level


# --- public paths -------------------------------------------------------------------


@pytest.mark.parametrize("base_url", [None, BASE_URL], ids=["without-base-url", "with-base-url"])
def test_public_paths_are_printed_for_a_valid_bundle(base_url):
    diagnostics = full_run(base_url=base_url)

    item = one(diagnostics, "public paths")
    assert item.level == "hint"
    assert f"exactly /mcp and {METADATA_PATH}" in item.message
    assert "no other path" in item.message


@pytest.mark.parametrize(
    "bundle", [None, McpExternalAuthConfig()], ids=["missing", "invalid"]
)
def test_public_paths_are_not_printed_without_a_valid_bundle(bundle):
    diagnostics = run(make_config(external_auth=bundle), World())

    assert named(diagnostics, "public paths") == []


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        (RESOURCE, ("/mcp", METADATA_PATH)),
        (
            "https://dev.example.test/api/mcp",
            ("/api/mcp", "/.well-known/oauth-protected-resource/api/mcp"),
        ),
    ],
    ids=["one-segment", "multi-segment"],
)
def test_public_paths_returns_the_mcp_path_and_the_metadata_path(resource, expected):
    bundle = McpExternalAuthConfig(
        issuer=ISSUER,
        jwks_url=JWKS_URL,
        resource=resource,
        allowed_subjects=["auth0|operator"],
    )

    assert public_paths(bundle) == expected
