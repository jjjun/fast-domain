"""``ai.doctor --base-url``: the exposure check against mocked servers.

``tests/integration_tests/ai/test_doctor_exposure.py`` runs it against the real app.
"""

from __future__ import annotations

import re

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.ops.doctor import run_ai_doctor
from tests.fixtures.ai_doctor import (
    BASE_URL,
    METADATA_PATH,
    NONCE,
    World,
    blocked,
    exposure,
    forward_when,
    full_run,
    healthy_idp,
    healthy_server,
    make_config,
    named,
    one,
    render,
    run,
    server_answer,
)

# --- exposure (--base-url) ----------------------------------------------------------


def raise_connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("boom")


def test_an_exact_forwarder_is_ok_and_names_the_count():
    diagnostics = full_run()

    item = exposure(diagnostics)
    assert item.level == "ok"
    assert "6 other path(s)" in item.message
    names = [line.name for line in diagnostics]
    assert names.index("exposure") > names.index("base-url origin")


def test_a_catch_all_forwarder_fails_and_lists_the_forwarded_paths():
    item = exposure(full_run(probe=healthy_server(fallback=server_answer)))

    assert item.level == "fail"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert f"{path} (HTTP 200)" in item.message
    assert re.search(r"/ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)", item.message)
    assert f"exactly /mcp and {METADATA_PATH}" in item.message


def test_only_the_openapi_url_forwarded_fails_and_lists_that_path_only():
    probe = healthy_server(fallback=forward_when(lambda path: path == "/openapi.json"))

    item = exposure(full_run(probe=probe))

    assert item.level == "fail"
    assert "/openapi.json (HTTP 200)" in item.message
    assert "/docs" not in item.message
    assert "/redoc" not in item.message
    assert "ai-doctor-probe" not in item.message


@pytest.mark.parametrize(
    ("predicate", "listed"),
    [
        (lambda path: path.startswith("/mcp"), r"/mcp-ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)"),
        (lambda path: path.endswith("/mcp"), r"/ai-doctor-probe-[0-9a-f]{16}/mcp \(HTTP 404\)"),
    ],
    ids=["prefix", "suffix"],
)
def test_only_a_near_miss_forwarded_warns(predicate, listed):
    item = exposure(full_run(probe=healthy_server(fallback=forward_when(predicate))))

    assert item.level == "warn"
    assert "prefix or a suffix" in item.message
    assert re.search(listed, item.message)
    assert item.message.count("ai-doctor-probe") == 1


def test_an_other_probe_and_a_near_miss_forwarded_fail_and_list_both():
    probe = healthy_server(
        fallback=forward_when(lambda path: path == "/openapi.json" or path.startswith("/mcp"))
    )

    item = exposure(full_run(probe=probe))

    assert item.level == "fail"
    assert "/openapi.json (HTTP 200)" in item.message
    assert re.search(r"/mcp-ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)", item.message)


def _other_body(request: httpx.Request) -> httpx.Response:
    return httpx.Response(server_answer(request).status_code, content=b"another body")


def _other_status(request: httpx.Request) -> httpx.Response:
    answer = server_answer(request)
    return httpx.Response(answer.status_code + 1, content=answer.content)


@pytest.mark.parametrize(
    "fallback", [_other_body, _other_status], ids=["same-status-other-body", "same-body-other-status"]
)
def test_a_probe_is_forwarded_only_when_status_and_body_both_equal(fallback):
    item = exposure(full_run(probe=healthy_server(fallback=fallback)))

    assert item.level == "ok"


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("boom"), httpx.ReadTimeout("slow")],
    ids=["connect-error", "read-timeout"],
)
def test_a_public_probe_that_raises_is_not_forwarded(error):
    def fallback(request):
        raise error

    item = exposure(full_run(probe=healthy_server(fallback=fallback)))

    assert item.level == "ok"
    assert "6 other path(s)" in item.message


def test_a_local_server_that_is_not_reachable_warns_and_sends_no_public_probe():
    local = World(fallback=raise_connect_error)
    probe = healthy_server()

    item = exposure(full_run(probe=probe, local=local))

    assert item.level == "warn"
    assert "http://127.0.0.1:8110" in item.message
    assert "--local-url" in item.message
    assert "ConnectError" in item.message
    assert probe.exposure_requests() == []


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000"])
def test_a_loopback_base_url_is_not_checked(host):
    base = f"http://{host}"
    config = make_config(resource=f"{base}/mcp")
    probe, local = World(fallback=blocked), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, config=config, base_url=base)

    assert exposure(diagnostics).level == "hint"
    assert "not checked" in exposure(diagnostics).message
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_base_url_equal_to_the_local_origin_is_not_checked():
    probe, local = healthy_server(), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, local_url=f"{BASE_URL}/")

    assert exposure(diagnostics).level == "hint"
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_base_url_with_another_origin_than_the_resource_is_not_checked():
    probe, local = World(fallback=blocked), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, base_url="https://other.example.test")

    item = exposure(diagnostics)
    assert item.level == "hint"
    assert "https://other.example.test" in item.message
    assert "https://dev.example.test" in item.message
    assert probe.exposure_requests() == []
    assert local.requests == []


@pytest.mark.parametrize(
    "local_url", ["not-a-url", "ftp://127.0.0.1:8110", "//127.0.0.1:8110", "http://"]
)
def test_an_invalid_local_url_fails_and_sends_no_exposure_request(local_url):
    probe, local = healthy_server(), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, local_url=local_url)

    item = one(diagnostics, "local-url")
    assert item.level == "fail"
    assert "--local-url" in item.message
    assert named(diagnostics, "exposure") == []
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_local_url_is_only_checked_with_a_base_url():
    diagnostics = run(make_config(), healthy_idp(), local_url="not-a-url")

    assert named(diagnostics, "local-url") == []
    assert named(diagnostics, "exposure") == []


def test_the_local_url_defaults_to_the_server_port_and_may_be_given():
    default_local, given_local = World(fallback=server_answer), World(fallback=server_answer)

    full_run(local=default_local)
    full_run(local=given_local, local_url="http://127.0.0.1:9000/")

    assert {str(request.url.copy_with(path="/")) for request in default_local.requests} == {
        "http://127.0.0.1:8110/"
    }
    assert {str(request.url.copy_with(path="/")) for request in given_local.requests} == {
        "http://127.0.0.1:9000/"
    }
    assert str(given_local.requests[0].url).startswith("http://127.0.0.1:9000/ai-doctor-probe-")


def test_a_docs_url_set_to_none_is_not_probed():
    local = World(fallback=server_answer)

    full_run(config=make_config(docs_url=None), local=local)

    paths = {request.url.path for request in local.requests}
    assert "/docs" not in paths
    assert {"/redoc", "/openapi.json"} <= paths


def test_without_any_docs_url_only_the_unknown_path_and_the_near_misses_are_probed():
    local = World(fallback=server_answer)
    config = make_config(docs_url=None, redoc_url=None, openapi_url=None)

    item = exposure(full_run(config=config, local=local))

    assert len(local.requests) == 3
    assert item.level == "ok"
    assert "3 other path(s)" in item.message


def test_a_two_segment_mcp_path_sends_the_sibling_probe():
    config = make_config(resource="https://dev.example.test/api/mcp")
    local = World(fallback=server_answer)

    full_run(probe=World(fallback=blocked), local=local, config=config)

    paths = [request.url.path for request in local.requests]
    nonce = NONCE.search(paths[0]).group(1)
    assert len(paths) == len(set(paths)) == 7
    assert set(paths) == {
        f"/ai-doctor-probe-{nonce}",
        f"/api/ai-doctor-probe-{nonce}",
        "/openapi.json",
        "/docs",
        "/redoc",
        f"/api/mcp-ai-doctor-probe-{nonce}",
        f"/ai-doctor-probe-{nonce}/api/mcp",
    }


def test_a_one_segment_mcp_path_does_not_send_the_sibling_probe_twice():
    local = World(fallback=server_answer)

    full_run(local=local)

    paths = [request.url.path for request in local.requests]
    nonce = NONCE.search(paths[0]).group(1)
    assert len(paths) == len(set(paths)) == 6
    assert set(paths) == {
        f"/ai-doctor-probe-{nonce}",
        "/openapi.json",
        "/docs",
        "/redoc",
        f"/mcp-ai-doctor-probe-{nonce}",
        f"/ai-doctor-probe-{nonce}/mcp",
    }


def test_a_server_that_answers_every_probe_with_an_empty_body_is_not_checked():
    local = World(fallback=lambda request: httpx.Response(404))
    probe = healthy_server()

    item = exposure(full_run(probe=probe, local=local))

    assert item.level == "warn"
    assert "empty body" in item.message
    assert probe.exposure_requests() == []


def test_a_probe_with_an_empty_local_body_is_skipped():
    def local_fallback(request):
        if request.url.path == "/docs":
            return httpx.Response(200)
        return server_answer(request)

    probe = healthy_server(fallback=server_answer)

    item = exposure(full_run(probe=probe, local=World(fallback=local_fallback)))

    assert item.level == "fail"
    assert "/docs" not in item.message
    assert "/docs" not in [request.url.path for request in probe.requests]


def _nonces(world: World) -> set[str]:
    found = (NONCE.search(request.url.path) for request in world.requests)
    return {match.group(1) for match in found if match}


def test_one_run_uses_one_nonce_and_two_runs_use_different_ones():
    first_local, first_probe = World(fallback=server_answer), healthy_server()
    second_local, second_probe = World(fallback=server_answer), healthy_server()

    full_run(probe=first_probe, local=first_local)
    full_run(probe=second_probe, local=second_local)

    first, second = _nonces(first_local), _nonces(second_local)
    assert len(first) == 1 and _nonces(first_probe) == first
    assert len(second) == 1 and _nonces(second_probe) == second
    assert first != second


def test_exposure_requests_are_anonymous_gets_and_no_redirect_is_followed():
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            307,
            headers={"location": "/elsewhere", "set-cookie": "session=abc"},
            content=b"moved",
        )

    probe, local = healthy_server(fallback=redirect), World(fallback=redirect)
    with (
        httpx.Client(transport=httpx.MockTransport(healthy_idp().handler)) as idp_client,
        httpx.Client(
            transport=httpx.MockTransport(probe.handler), follow_redirects=True
        ) as probe_client,
        httpx.Client(
            transport=httpx.MockTransport(local.handler), follow_redirects=True
        ) as local_client,
    ):
        diagnostics = run_ai_doctor(
            make_config(),
            base_url=BASE_URL,
            idp_client=idp_client,
            probe_client=probe_client,
            local_client=local_client,
        )

    assert exposure(diagnostics).level == "fail"
    for world in (probe, local):
        requests = world.exposure_requests()
        assert len(requests) == 6
        assert {request.method for request in requests} == {"GET"}
        for request in requests:
            assert "authorization" not in request.headers
            assert "cookie" not in request.headers
        assert "/elsewhere" not in [request.url.path for request in world.requests]


@pytest.mark.parametrize("forwarded", [True, False], ids=["forwarded", "not-forwarded"])
def test_no_probe_body_or_header_value_is_printed(forwarded):
    marker = "MARKER-7f3a9c"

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

    probe = healthy_server(fallback=leaking if forwarded else other_leaking)

    diagnostics = full_run(probe=probe, local=World(fallback=leaking))

    assert exposure(diagnostics).level == ("fail" if forwarded else "ok")
    assert marker not in render(diagnostics)
