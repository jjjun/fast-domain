"""``ai.doctor --mount``: a run against an extra mount of ``config.ai.mounts``."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.api.mount_validation import mount_problems
from fast_domain.ai.config import McpExternalAuthConfig, McpMount
from fast_domain.ai.ops import doctor as doctor_module
from fast_domain.ai.ops.doctor import configuration as configuration_module
from fast_domain.ai.ops.doctor import run_ai_doctor
from tests.fixtures.ai_doctor import (
    BASE_URL,
    DISCOVERY_URL,
    JWKS_URL,
    MCP_URL,
    METADATA_PATH,
    METADATA_URL,
    NONCE,
    SHOP_DISCOVERY_URL,
    SHOP_ISSUER,
    SHOP_JWKS_URL,
    SHOP_METADATA_PATH,
    SHOP_METADATA_URL,
    SHOP_PATH,
    SHOP_RESOURCE,
    SHOP_SITE,
    World,
    blocked,
    exposure,
    forward_when,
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

FACTORY = "tests.fixtures.ai_mount_factories:create_probe_mount"
SHOP_PUBLIC = f"{SHOP_PATH}, {SHOP_METADATA_PATH}, /mcp and {METADATA_PATH}"


def make_mount(
    name: str = "shop",
    path: str = SHOP_PATH,
    *,
    external_auth: Any = "default",
    **overrides: Any,
) -> McpMount:
    if external_auth == "default":
        external_auth = McpExternalAuthConfig(
            issuer=SHOP_ISSUER,
            jwks_url=SHOP_JWKS_URL,
            resource=f"{BASE_URL}{path}",
            allowed_subjects=["auth0|shop"],
        )
    return McpMount(
        name=name,
        path=path,
        app_factory=FACTORY,
        external_auth=external_auth,
        **overrides,
    )


def shop_run(
    probe: World | None = None,
    *,
    config: SimpleNamespace | None = None,
    idp: World | None = None,
    **kwargs: Any,
):
    """A ``--mount shop`` run against a healthy shop IdP and server."""
    config = config if config is not None else make_config(make_mount())
    return full_run(
        idp,
        probe,
        config=config,
        mount="shop",
        site=SHOP_SITE,
        **kwargs,
    )


def failures_and_warnings(diagnostics):
    return [item for item in diagnostics if item.level in ("fail", "warn")]

@pytest.mark.parametrize("mount", [None, "default"])
def test_the_default_mount_is_checked_without_mount_or_with_default(mount):
    idp, probe = healthy_idp(), healthy_server()
    config = make_config(make_mount())

    diagnostics = full_run(idp, probe, config=config, mount=mount)

    assert idp.seen() == [("GET", DISCOVERY_URL), ("GET", JWKS_URL)]
    assert probe.seen_checks() == [("GET", METADATA_URL), ("POST", MCP_URL)]
    assert one(diagnostics, "external_auth present").message == (
        "config.ai.external_auth is set"
    )
    assert failures_and_warnings(diagnostics) == []


def test_mount_default_gives_the_same_diagnostics_as_no_mount():
    config = make_config(make_mount())

    without = full_run(config=config)
    named_default = full_run(config=config, mount="default")

    assert [(i.level, i.name, i.message) for i in without] == [
        (i.level, i.name, i.message) for i in named_default
    ]


def test_an_unknown_mount_is_one_failure_that_lists_the_configured_names():
    config = make_config(make_mount("shop"), make_mount("other", "/other/mcp"))
    idp, probe, local = World(), World(), World()

    diagnostics = run(
        config, idp, probe=probe, local=local, base_url=BASE_URL, mount="missing"
    )

    assert len(diagnostics) == 1
    item = diagnostics[0]
    assert (item.level, item.name) == ("fail", "mount")
    assert "'missing'" in item.message
    for known in ("default", "shop", "other"):
        assert known in item.message
    assert idp.requests == probe.requests == local.requests == []


def test_an_unknown_mount_without_any_extra_mount_lists_the_default_only():
    diagnostics = run(make_config(), World(), mount="shop")

    assert len(diagnostics) == 1
    assert diagnostics[0].level == "fail"
    assert diagnostics[0].message.endswith("configured mounts: default")


def test_the_name_of_an_unknown_mount_is_printed_with_repr_and_cut():
    diagnostics = run(make_config(), World(), mount="x" * 500 + "\nforged [ok] line")

    message = diagnostics[0].message
    assert "\n" not in message
    assert "x" * 201 not in message


def test_a_chosen_mount_is_checked_with_its_own_bundle_and_path():
    idp, probe = healthy_idp(site=SHOP_SITE), healthy_server(site=SHOP_SITE)
    local = World(fallback=server_answer)

    diagnostics = shop_run(probe, idp=idp, local=local)

    assert failures_and_warnings(diagnostics) == []
    assert idp.seen() == [("GET", SHOP_DISCOVERY_URL), ("GET", SHOP_JWKS_URL)]
    assert probe.seen_checks() == [("GET", SHOP_METADATA_URL), ("POST", SHOP_RESOURCE)]
    assert one(diagnostics, "external_auth present").message == (
        "mount 'shop' external_auth is set"
    )
    for name in ("idp issuer", "idp jwks", "metadata route", "challenge", "exposure"):
        assert one(diagnostics, name).level == "ok"
    for request in idp.requests + probe.requests + local.requests:
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers


def test_the_bundle_of_the_default_mount_is_not_used_for_a_chosen_mount():
    # The default bundle is invalid, the chosen mount's is fine.
    config = make_config(make_mount(), external_auth=McpExternalAuthConfig())

    diagnostics = shop_run(config=config)

    assert failures_and_warnings(diagnostics) == []


def test_a_chosen_mount_is_checked_when_only_the_mount_has_a_bundle():
    config = make_config(make_mount(), external_auth=None)

    shop = shop_run(config=config)
    default = run(config, World())

    assert failures_and_warnings(shop) == []
    assert one(default, "external_auth present").level == "fail"
    assert one(default, "idp").level == "warn"


def test_an_invalid_bundle_of_the_chosen_mount_skips_the_idp_and_base_url_checks():
    bundle = McpExternalAuthConfig(
        issuer="http://shop.example.auth0.com/",
        jwks_url=SHOP_JWKS_URL,
        resource=SHOP_RESOURCE,
        allowed_subjects=[],
    )
    config = make_config(make_mount(external_auth=bundle))
    expected = bundle.validate(auth_issuer="fast_domain-api", allow_http_loopback=True)
    idp, probe = World(), World()

    diagnostics = run(config, idp, probe=probe, base_url=BASE_URL, mount="shop")

    lines = named(diagnostics, "external_auth config")
    assert len(expected) >= 2
    assert [line.message for line in lines] == expected
    assert {line.level for line in lines} == {"fail"}
    assert one(diagnostics, "idp").level == "warn"
    assert idp.requests == [] and probe.requests == []


def test_a_bundle_of_the_wrong_type_is_a_failure_and_not_a_crash():
    config = make_config(make_mount(external_auth={"issuer": SHOP_ISSUER}))
    idp, probe = World(), World()

    diagnostics = run(config, idp, probe=probe, base_url=BASE_URL, mount="shop")

    assert one(diagnostics, "external_auth config").level == "fail"
    assert "McpExternalAuthConfig" in one(diagnostics, "external_auth config").message
    assert one(diagnostics, "idp").level == "warn"
    assert idp.requests == [] and probe.requests == []


def test_the_path_of_the_mount_is_probed_and_the_mismatch_with_resource_fails():
    bundle = McpExternalAuthConfig(
        issuer=SHOP_ISSUER,
        jwks_url=SHOP_JWKS_URL,
        resource=f"{BASE_URL}/elsewhere/mcp",
        allowed_subjects=["auth0|shop"],
    )
    metadata_url = f"{BASE_URL}/.well-known/oauth-protected-resource/elsewhere/mcp"
    probe = World(fallback=blocked)
    probe.add(
        "GET",
        metadata_url,
        json={"resource": bundle.resource, "authorization_servers": [SHOP_ISSUER]},
    )
    probe.add(
        "POST",
        SHOP_RESOURCE,
        status=401,
        headers={"www-authenticate": f'Bearer resource_metadata="{metadata_url}"'},
    )
    config = make_config(make_mount(external_auth=bundle))

    diagnostics = shop_run(probe, config=config)

    assert ("POST", SHOP_RESOURCE) in probe.seen_checks()
    assert one(diagnostics, "challenge").level == "ok"
    problems = named(diagnostics, "mount config")
    assert any("must equal the mount path" in problem.message for problem in problems)


def test_a_mount_without_a_bundle_warns_and_skips_the_idp_and_base_url_checks():
    config = make_config(make_mount(external_auth=None))
    idp, probe, local = World(), World(), World()

    diagnostics = run(
        config, idp, probe=probe, local=local, base_url=BASE_URL, mount="shop"
    )

    present = one(diagnostics, "external_auth present")
    assert present.level == "warn"
    assert "admin tokens only" in present.message
    assert one(diagnostics, "idp").level == "warn"
    assert [item for item in diagnostics if item.level == "fail"] == []
    assert named(diagnostics, "public paths") == []
    assert idp.requests == probe.requests == local.requests == []


@pytest.mark.parametrize(
    ("accepted", "expected"),
    [
        (True, "admin tokens are accepted next to external tokens"),
        (False, "admin tokens are refused; only external tokens are accepted"),
    ],
    ids=["accepted", "refused"],
)
def test_accept_admin_tokens_of_the_chosen_mount_is_one_line(accepted, expected):
    config = make_config(make_mount(accept_admin_tokens=accepted))

    item = one(shop_run(config=config), "accept_admin_tokens")

    assert item.level == "hint"
    assert "'shop'" in item.message
    assert expected in item.message


def test_accept_admin_tokens_that_is_not_a_bool_is_reported_with_the_problem():
    config = make_config(make_mount(accept_admin_tokens="yes"))

    diagnostics = shop_run(config=config)

    assert "'yes' is not a bool" in one(diagnostics, "accept_admin_tokens").message
    assert any(
        "accept_admin_tokens must be a bool" in item.message
        for item in named(diagnostics, "mount config")
    )


def test_a_default_run_has_no_accept_admin_tokens_line():
    config = make_config(make_mount())

    assert named(full_run(config=config), "accept_admin_tokens") == []


def test_the_problems_of_mount_problems_are_failures_in_every_run(monkeypatch):
    config = make_config(make_mount("shop"), make_mount("twin", SHOP_PATH))
    expected = mount_problems(config)
    calls: list[Any] = []

    def counting(cfg):
        calls.append(cfg)
        return mount_problems(cfg)

    monkeypatch.setattr(configuration_module, "mount_problems", counting)
    assert len(expected) >= 2

    for mount in (None, "default", "shop", "twin"):
        calls.clear()
        idp = World(fallback=lambda request: httpx.Response(404))
        diagnostics = run(config, idp, mount=mount)

        lines = named(diagnostics, "mount config")
        assert [line.message for line in lines] == expected, mount
        assert {line.level for line in lines} == {"fail"}
        assert len(calls) == 1, mount


def test_an_unknown_mount_name_does_not_run_mount_problems(monkeypatch):
    def forbidden(cfg):
        raise AssertionError("mount_problems must not run for an unknown mount")

    monkeypatch.setattr(configuration_module, "mount_problems", forbidden)

    diagnostics = run(make_config(make_mount()), World(), mount="missing")

    assert [item.name for item in diagnostics] == ["mount"]


def test_a_valid_mount_configuration_is_one_ok_line_and_none_without_mounts():
    with_mounts = full_run(config=make_config(make_mount()))

    item = one(with_mounts, "mount config")
    assert (item.level, item.message) == ("ok", "config.ai.mounts is valid")
    assert named(full_run(), "mount config") == []


def other_origin_mount() -> McpMount:
    bundle = McpExternalAuthConfig(
        issuer=SHOP_ISSUER,
        jwks_url=SHOP_JWKS_URL,
        resource="https://other.example.test/other/mcp",
        allowed_subjects=["auth0|other"],
    )
    return make_mount("other", "/other/mcp", external_auth=bundle)


def test_public_paths_list_every_mount_on_the_origin_with_the_checked_one_first():
    config = make_config(make_mount(), other_origin_mount())

    default = one(full_run(config=config), "public paths")
    shop = one(shop_run(config=config), "public paths")

    tail = "; no other path of the server needs to be public"
    assert default.level == shop.level == "hint"
    assert default.message.endswith(
        f"exactly /mcp, {METADATA_PATH}, {SHOP_PATH} and {SHOP_METADATA_PATH}{tail}"
    )
    assert shop.message.endswith(f"exactly {SHOP_PUBLIC}{tail}")
    assert "/other/mcp" not in default.message + shop.message


def test_public_paths_are_unchanged_when_no_other_mount_shares_the_origin():
    config = make_config(other_origin_mount(), make_mount(external_auth=None))

    item = one(full_run(config=config), "public paths")

    assert f"exactly /mcp and {METADATA_PATH}; no other path" in item.message


def test_the_public_paths_of_a_chosen_mount_include_the_default_mount():
    config = make_config(make_mount())

    item = one(shop_run(config=config, base_url=None), "public paths")

    assert item.message.count(f"exactly {SHOP_PUBLIC};") == 1


def test_a_forwarder_passing_exactly_the_paths_of_both_mounts_gets_no_failure():
    public = {"/mcp", METADATA_PATH, SHOP_PATH, SHOP_METADATA_PATH}
    config = make_config(make_mount())
    forward = forward_when(lambda path: path in public)

    default = full_run(probe=healthy_server(fallback=forward), config=config)
    shop = shop_run(healthy_server(fallback=forward, site=SHOP_SITE), config=config)

    for diagnostics in (default, shop):
        assert [item for item in diagnostics if item.level == "fail"] == []
        assert one(diagnostics, "exposure").level == "ok"


def test_a_catch_all_forwarder_in_front_of_a_mount_fails_and_lists_every_public_path():
    probe = healthy_server(fallback=server_answer, site=SHOP_SITE)

    item = exposure(shop_run(probe))

    assert item.level == "fail"
    assert f"restrict the forwarder to exactly {SHOP_PUBLIC}" in item.message
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert f"{path} (HTTP 200)" in item.message


def test_a_near_miss_of_the_chosen_mount_warns_and_anchors_to_every_public_path():
    probe = healthy_server(
        fallback=forward_when(lambda path: path.startswith(SHOP_PATH)), site=SHOP_SITE
    )

    item = exposure(shop_run(probe))

    assert item.level == "warn"
    assert f"the exact MCP path {SHOP_PATH} " in item.message
    assert re.search(rf"{SHOP_PATH}-ai-doctor-probe-[0-9a-f]{{16}} \(HTTP 404\)", item.message)
    assert f"anchor the rule to exactly {SHOP_PUBLIC}" in item.message


def test_the_probes_of_a_chosen_mount_are_built_from_its_path_and_are_never_public():
    local = World(fallback=server_answer)
    config = make_config(make_mount())

    shop_run(healthy_server(site=SHOP_SITE), config=config, local=local)

    paths = [request.url.path for request in local.requests]
    nonce = NONCE.search(paths[0]).group(1)
    assert len(paths) == len(set(paths)) == 7
    assert set(paths) == {
        f"/ai-doctor-probe-{nonce}",
        f"/shop/ai-doctor-probe-{nonce}",
        "/openapi.json",
        "/docs",
        "/redoc",
        f"/shop/mcp-ai-doctor-probe-{nonce}",
        f"/ai-doctor-probe-{nonce}/shop/mcp",
    }
    public = {"/mcp", METADATA_PATH, SHOP_PATH, SHOP_METADATA_PATH}
    assert public.isdisjoint(paths)


def test_the_probes_of_a_default_run_ignore_the_paths_of_the_extra_mounts():
    local = World(fallback=server_answer)

    full_run(local=local, config=make_config(make_mount()))

    paths = {request.url.path for request in local.requests}
    assert len(local.requests) == 6
    assert not any("shop" in path for path in paths)


def test_a_default_run_names_the_extra_mounts_and_the_mount_option():
    config = make_config(make_mount(), other_origin_mount())

    diagnostics = full_run(config=config)

    item = one(diagnostics, "mount")
    assert item.level == "hint"
    assert "'shop'" not in item.message
    assert "shop, other" in item.message
    assert "not checked" in item.message
    assert "--mount NAME" in item.message


def test_a_default_run_without_extra_mounts_has_no_mount_line():
    assert named(full_run(), "mount") == []
    assert named(full_run(config=make_config()), "mount") == []


@pytest.mark.parametrize("bundle", ["default", None], ids=["with-bundle", "without-bundle"])
def test_the_first_diagnostic_of_a_mount_run_names_the_mount(bundle):
    config = make_config(make_mount(external_auth=bundle))

    diagnostics = run(
        config,
        healthy_idp(site=SHOP_SITE),
        probe=healthy_server(site=SHOP_SITE),
        mount="shop",
    )

    first = diagnostics[0]
    assert (first.level, first.name) == ("hint", "mount")
    assert "'shop'" in first.message
    assert repr(SHOP_PATH) in first.message


def test_the_output_of_a_mount_run_never_contains_key_material():
    jwk = make_rsa_jwk()
    ec_jwk = make_ec_jwk()
    idp = healthy_idp(site=SHOP_SITE)
    idp.add("GET", SHOP_JWKS_URL, json={"keys": [jwk, ec_jwk]})

    output = render(shop_run(idp=idp))

    assert jwk["n"] not in output
    assert ec_jwk["x"] not in output
    assert "rsa-key-1" not in output
    assert "BEGIN" not in output


@pytest.mark.parametrize("forwarded", [True, False], ids=["forwarded", "not-forwarded"])
def test_no_probe_body_or_header_value_of_a_mount_run_is_printed(forwarded):
    marker = "MARKER-5d1e8b"

    def leaking(request: httpx.Request) -> httpx.Response:
        answer = server_answer(request)
        return httpx.Response(
            answer.status_code,
            content=answer.content + marker.encode(),
            headers={"x-leak": marker, "set-cookie": f"leak={marker}"},
        )

    def other_leaking(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, content=marker.encode(), headers={"x-leak": marker, "location": f"/{marker}"}
        )

    probe = healthy_server(
        fallback=leaking if forwarded else other_leaking, site=SHOP_SITE
    )

    diagnostics = shop_run(probe, local=World(fallback=leaking))

    assert exposure(diagnostics).level == ("fail" if forwarded else "ok")
    assert marker not in render(diagnostics)


def test_a_mount_run_uses_the_same_clients_as_a_default_run(monkeypatch):
    calls: list[dict[str, Any]] = []
    world = healthy_idp(site=SHOP_SITE)

    def fake_build(**kwargs):
        calls.append(kwargs)
        return httpx.Client(transport=httpx.MockTransport(world.handler))

    monkeypatch.setattr(doctor_module, "build_routed_httpx_client", fake_build)

    diagnostics = run_ai_doctor(make_config(make_mount()), mount="shop")

    assert calls == [{"profile": "auth", "timeout": 10.0, "follow_redirects": False}]
    assert one(diagnostics, "idp discovery").level == "ok"
