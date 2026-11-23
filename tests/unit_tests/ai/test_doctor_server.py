"""``ai.doctor --base-url``: the checks of the server's own routes (HTTP mocked)."""

from __future__ import annotations

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.config import McpExternalAuthConfig
from tests.fixtures.ai_doctor import (
    BASE_URL,
    CHALLENGE,
    ISSUER,
    MCP_URL,
    METADATA_URL,
    RESOURCE,
    World,
    full_run,
    healthy_idp,
    healthy_server,
    make_config,
    named,
    one,
    run,
)

# --- this server (--base-url) ---------------------------------------------------


def test_metadata_route_with_the_expected_document_is_ok():
    assert one(full_run(), "metadata route").level == "ok"


@pytest.mark.parametrize(
    "response",
    [
        {"status": 404},
        {"error": httpx.ConnectError("boom")},
        {"content": b"<html></html>"},
        {"json": {"resource": "https://dev.example.test/other", "authorization_servers": [ISSUER]}},
        {"json": {"resource": RESOURCE, "authorization_servers": ["https://other.example.test/"]}},
        {"json": {"resource": RESOURCE, "authorization_servers": [ISSUER, "https://other.example.test/"]}},
        {"json": {"resource": RESOURCE}},
    ],
    ids=["404", "connect-error", "not-json", "resource", "server", "extra-server", "missing-servers"],
)
def test_metadata_route_that_is_missing_or_differs_fails(response):
    probe = healthy_server()
    probe.add("GET", METADATA_URL, **response)

    assert one(full_run(probe=probe), "metadata route").level == "fail"


def test_challenge_with_the_expected_resource_metadata_is_ok():
    item = one(full_run(), "challenge")

    assert item.level == "ok"
    assert "redirect" not in item.message


@pytest.mark.parametrize(
    "response",
    [
        {"status": 200},
        {"status": 403, "headers": {"www-authenticate": CHALLENGE}},
        {"status": 401},
        {"status": 401, "headers": {"www-authenticate": "Bearer"}},
        {
            "status": 401,
            "headers": {
                "www-authenticate": 'Bearer resource_metadata="https://other.example.test/.well-known/oauth-protected-resource/mcp"'
            },
        },
        {"status": 404},
        {"error": httpx.ConnectError("boom")},
    ],
    ids=["200", "403", "no-header", "bare-bearer", "other-metadata-url", "404", "connect-error"],
)
def test_challenge_that_is_not_the_expected_401_fails(response):
    probe = healthy_server()
    probe.add("POST", MCP_URL, **response)

    assert one(full_run(probe=probe), "challenge").level == "fail"


def test_the_slash_redirect_of_the_mount_is_followed_once():
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": "http://dev.example.test/mcp/"})
    probe.add(
        "POST", f"{MCP_URL}/", status=401, headers={"www-authenticate": CHALLENGE}
    )

    item = one(full_run(probe=probe), "challenge")

    assert item.level == "warn"
    assert "/mcp/" in item.message
    assert "redirected" in item.message
    assert "forwarder" in item.message
    assert "does not follow redirects" in item.message
    assert probe.seen_checks() == [
        ("GET", METADATA_URL),
        ("POST", MCP_URL),
        ("POST", f"{MCP_URL}/"),
    ]


def test_a_permanent_slash_redirect_is_followed_like_a_temporary_one():
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=308, headers={"location": f"{MCP_URL}/"})
    probe.add(
        "POST", f"{MCP_URL}/", status=401, headers={"www-authenticate": CHALLENGE}
    )

    item = one(full_run(probe=probe), "challenge")

    assert item.level == "warn"
    assert "redirected" in item.message
    assert probe.seen_checks() == [
        ("GET", METADATA_URL),
        ("POST", MCP_URL),
        ("POST", f"{MCP_URL}/"),
    ]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.test/elsewhere",
        "https://dev.example.test/other/",
        "https://dev.example.test/mcp",
        "",
    ],
)
def test_other_redirects_are_not_followed(location):
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": location})

    item = one(full_run(probe=probe), "challenge")

    assert item.level == "fail"
    assert "HTTP 307" in item.message
    assert probe.seen_checks() == [("GET", METADATA_URL), ("POST", MCP_URL)]


def test_a_slash_redirect_that_does_not_lead_to_the_challenge_fails():
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": "https://dev.example.test/mcp/"})
    probe.add("POST", f"{MCP_URL}/", status=200)

    assert one(full_run(probe=probe), "challenge").level == "fail"


def test_base_url_origin_equal_to_the_resource_origin_is_ok():
    assert one(full_run(), "base-url origin").level == "ok"


def test_base_url_origin_differing_from_the_resource_warns():
    probe = World()
    probe.add(
        "GET",
        "http://127.0.0.1:8000/.well-known/oauth-protected-resource/mcp",
        json={"resource": RESOURCE, "authorization_servers": [ISSUER]},
    )
    probe.add(
        "POST",
        "http://127.0.0.1:8000/mcp",
        status=401,
        headers={"www-authenticate": CHALLENGE},
    )

    diagnostics = run(make_config(), healthy_idp(), probe=probe, base_url="http://127.0.0.1:8000/")

    item = one(diagnostics, "base-url origin")
    assert item.level == "warn"
    assert "http://127.0.0.1:8000" in item.message
    assert "https://dev.example.test" in item.message
    assert one(diagnostics, "metadata route").level == "ok"
    assert one(diagnostics, "challenge").level == "ok"


@pytest.mark.parametrize("base_url", ["not-a-url", "ftp://dev.example.test", "//dev.example.test", "http://"])
def test_an_invalid_base_url_fails_without_probing(base_url):
    probe = World()

    diagnostics = run(make_config(), healthy_idp(), probe=probe, base_url=base_url)

    assert one(diagnostics, "base-url").level == "fail"
    assert probe.requests == []
    assert named(diagnostics, "metadata route") == []


def test_an_empty_base_url_is_treated_like_no_base_url():
    probe = World()

    diagnostics = run(make_config(), healthy_idp(), probe=probe, base_url="")

    assert probe.requests == []
    assert named(diagnostics, "base-url") == []
    assert diagnostics == run(make_config(), healthy_idp())


def test_base_url_checks_are_skipped_with_the_idp_checks_when_the_config_is_invalid():
    bundle = McpExternalAuthConfig()
    probe = World()

    diagnostics = run(make_config(external_auth=bundle), World(), probe=probe, base_url=BASE_URL)

    assert probe.requests == []
    assert one(diagnostics, "idp").level == "warn"
