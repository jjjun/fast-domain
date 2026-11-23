"""``ai.doctor``: a whole run, its output and its default clients (HTTP mocked)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.ops import doctor as doctor_module
from fast_domain.ai.ops.doctor import run_ai_doctor
from tests.fixtures.ai_doctor import (
    BASE_URL,
    DISCOVERY_URL,
    JWKS_URL,
    MCP_URL,
    METADATA_URL,
    World,
    full_run,
    healthy_idp,
    healthy_server,
    make_config,
    make_ec_jwk,
    make_rsa_jwk,
    named,
    one,
    render,
    run,
    server_answer,
)

# --- a healthy setup ----------------------------------------------------------


def test_a_healthy_setup_has_no_failure_or_warning():
    diagnostics = full_run()

    assert [item for item in diagnostics if item.level in ("fail", "warn")] == []
    assert {item.name for item in diagnostics} == {
        "external_auth present",
        "external_auth config",
        "production opt-in",
        "public paths",
        "idp discovery",
        "idp issuer",
        "idp jwks_uri",
        "idp pkce",
        "idp endpoints",
        "idp iss parameter",
        "idp client registration",
        "idp offline_access",
        "idp jwks",
        "metadata route",
        "challenge",
        "base-url origin",
        "exposure",
    }


def test_only_the_listed_requests_are_made_and_all_are_anonymous():
    idp, probe, local = healthy_idp(), healthy_server(), World(fallback=server_answer)

    full_run(idp, probe, local=local)

    assert idp.seen() == [("GET", DISCOVERY_URL), ("GET", JWKS_URL)]
    assert probe.seen_checks() == [("GET", METADATA_URL), ("POST", MCP_URL)]
    assert len(probe.exposure_requests()) == len(local.requests) == 6
    for request in idp.requests + probe.requests + local.requests:
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers


def test_without_a_base_url_the_server_is_not_probed():
    idp, probe, local = healthy_idp(), World(), World()

    diagnostics = run(make_config(), idp, probe=probe, local=local)

    assert probe.requests == []
    assert local.requests == []
    assert named(diagnostics, "metadata route") == []
    assert named(diagnostics, "challenge") == []
    assert named(diagnostics, "base-url origin") == []
    assert named(diagnostics, "exposure") == []


# --- output safety ----------------------------------------------------------------


def test_output_never_contains_key_material():
    jwk = make_rsa_jwk()
    ec_jwk = make_ec_jwk()
    idp = healthy_idp()
    idp.add("GET", JWKS_URL, json={"keys": [jwk, ec_jwk]})

    output = render(full_run(idp=idp))

    assert jwk["n"] not in output
    assert jwk["e"] not in output
    assert ec_jwk["x"] not in output
    assert ec_jwk["y"] not in output
    assert "rsa-key-1" not in output
    assert "ec-key-1" not in output
    assert "BEGIN" not in output


def test_remote_values_are_printed_with_repr_and_truncated():
    hostile = "https://evil.example.test/" + "a" * 500 + "\nforged [ok] line"
    diagnostics = run(
        make_config(),
        healthy_idp(
            issuer=hostile,
            jwks_uri=hostile,
            code_challenge_methods_supported=[hostile],
            authorization_endpoint=hostile,
            registration_endpoint=hostile,
        ),
    )

    for item in diagnostics:
        assert "\n" not in item.message
    assert "a" * 201 not in render(diagnostics)
    assert "forged [ok] line" not in render(diagnostics)
    assert "\\nforged" not in render(diagnostics)  # cut off before the newline


def test_a_newline_in_a_short_remote_value_is_escaped():
    diagnostics = run(make_config(), healthy_idp(issuer="https://x.example.test/\nforged"))

    message = one(diagnostics, "idp issuer").message
    assert "\n" not in message
    assert "\\nforged" in message


# --- default clients ----------------------------------------------------------------


def test_the_idp_requests_use_the_auth_egress_profile_without_redirects(monkeypatch):
    calls: list[dict[str, Any]] = []
    world = healthy_idp()

    def fake_build(**kwargs):
        calls.append(kwargs)
        return httpx.Client(transport=httpx.MockTransport(world.handler))

    monkeypatch.setattr(doctor_module, "build_routed_httpx_client", fake_build)

    diagnostics = run_ai_doctor(make_config())

    assert calls == [{"profile": "auth", "timeout": 10.0, "follow_redirects": False}]
    assert one(diagnostics, "idp discovery").level == "ok"


def test_the_base_url_probe_uses_a_plain_client_without_redirects():
    client = doctor_module._build_probe_client()
    try:
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(5.0)
    finally:
        client.close()


def test_a_client_built_by_the_doctor_is_closed_but_an_injected_one_is_not(monkeypatch):
    built = httpx.Client(transport=httpx.MockTransport(healthy_idp().handler))
    monkeypatch.setattr(doctor_module, "build_routed_httpx_client", lambda **_: built)

    run_ai_doctor(make_config())

    assert built.is_closed

    injected = httpx.Client(transport=httpx.MockTransport(healthy_idp().handler))
    run_ai_doctor(make_config(), idp_client=injected)
    assert not injected.is_closed
    injected.close()


def test_the_local_client_ignores_the_environment_and_does_not_follow_redirects():
    client = doctor_module._build_local_client()
    try:
        assert client.trust_env is False
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(5.0)
    finally:
        client.close()


def test_the_local_client_built_by_the_doctor_is_closed_but_an_injected_one_is_not(monkeypatch):
    local = World(fallback=server_answer)
    built = httpx.Client(transport=httpx.MockTransport(local.handler))
    monkeypatch.setattr(doctor_module, "_build_local_client", lambda: built)

    def doctor_run(**clients):
        with (
            httpx.Client(transport=httpx.MockTransport(healthy_idp().handler)) as idp_client,
            httpx.Client(transport=httpx.MockTransport(healthy_server().handler)) as probe_client,
        ):
            return run_ai_doctor(
                make_config(),
                base_url=BASE_URL,
                idp_client=idp_client,
                probe_client=probe_client,
                **clients,
            )

    doctor_run()

    assert built.is_closed
    assert local.requests

    injected = httpx.Client(transport=httpx.MockTransport(local.handler))
    doctor_run(local_client=injected)
    assert not injected.is_closed
    injected.close()
