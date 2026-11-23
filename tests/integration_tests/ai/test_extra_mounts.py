"""Integration tests for extra MCP mounts (``config.ai.mounts``).

Two mounts share one IdP and differ in resource, path and allowed subjects. The
guard is the wall between them: the token audience and the subject allowlist.
"""

from __future__ import annotations

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from fastapi import FastAPI
from starlette.routing import Mount

from fast_domain.ai.api import setup_ai_feature
from fast_domain.ai.config import McpExternalAuthConfig, McpMount
from fast_domain.config import config
from fast_domain.testing import (
    authenticated_request,
    create_test_user_with_role,
    mock_external_idp,
)
from tests.fixtures.ai_http import GUARD_LOGGER_NAME, INIT_BODY, MCP_HEADERS, build_app
from tests.fixtures.ai_mount_factories import LIFESPAN_EVENTS

FACTORIES = "tests.fixtures.ai_mount_factories"
PROBE = f"{FACTORIES}:create_probe_mount"
MCPSERVER = f"{FACTORIES}:create_mcpserver_mount"

ORIGIN = "https://api.example.test"
PATH_A = "/stores/a/mcp"
PATH_B = "/stores/b/mcp"
RESOURCE_A = ORIGIN + PATH_A
RESOURCE_B = ORIGIN + PATH_B
METADATA_A = "/.well-known/oauth-protected-resource" + PATH_A
METADATA_B = "/.well-known/oauth-protected-resource" + PATH_B
SUBJECT_A = "idp|operator-a"
SUBJECT_B = "idp|operator-b"


@pytest.fixture(autouse=True)
def lifespan_events():
    LIFESPAN_EVENTS.clear()
    yield LIFESPAN_EVENTS
    LIFESPAN_EVENTS.clear()


@pytest.fixture
def idp(monkeypatch):
    return mock_external_idp(monkeypatch, audience=RESOURCE_A, subject=SUBJECT_A)


def _mount(idp, name, path, subject, *, factory=PROBE, **overrides) -> McpMount:
    values = {
        "name": name,
        "path": path,
        "app_factory": factory,
        "external_auth": McpExternalAuthConfig(
            issuer=idp.issuer,
            jwks_url=idp.jwks_url,
            resource=ORIGIN + path,
            allowed_subjects=[subject],
        ),
        "params": {"shop": name},
    }
    values.update(overrides)
    return McpMount(**values)


@pytest.fixture
def mounts(monkeypatch, ai_enabled, idp):
    """Mount ``a`` accepts admin tokens; mount ``b`` takes external tokens only."""
    configured = [
        _mount(idp, "a", PATH_A, SUBJECT_A),
        _mount(idp, "b", PATH_B, SUBJECT_B, accept_admin_tokens=False),
    ]
    monkeypatch.setattr(config.ai, "mounts", configured)
    return configured


@pytest.fixture
def mcpserver_mounts(monkeypatch, ai_enabled, idp):
    configured = [
        _mount(idp, "a", PATH_A, SUBJECT_A, factory=MCPSERVER),
        _mount(idp, "b", PATH_B, SUBJECT_B, factory=MCPSERVER),
    ]
    monkeypatch.setattr(config.ai, "mounts", configured)
    return configured


def _post(client, path, token=None, *, body=INIT_BODY, headers=None):
    request_headers = dict(MCP_HEADERS)
    if token is not None:
        request_headers["Authorization"] = f"Bearer {token}"
    request_headers.update(headers or {})
    return client.post(path, json=body, headers=request_headers, follow_redirects=False)


def _rpc(client, path, token, method, params=None):
    body = {"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}
    return _post(client, path, token, body=body)


def _token_a(idp, **claims):
    return idp.mint(aud=RESOURCE_A, sub=SUBJECT_A, **claims)


def _token_b(idp, **claims):
    return idp.mint(aud=RESOURCE_B, sub=SUBJECT_B, **claims)


def _messages(log) -> list[str]:
    return [
        record.getMessage()
        for record in log.records
        if record.name == GUARD_LOGGER_NAME
    ]


# --- the wall between mounts ----------------------------------------------------


def test_a_token_for_mount_a_is_rejected_at_mount_b(auth_client_factory, mounts, idp):
    client = auth_client_factory(build_app())
    with client:
        at_a = _post(client, PATH_A, _token_a(idp))
        at_b = _post(client, PATH_B, _token_a(idp))

    assert at_a.status_code == 200
    assert at_b.status_code == 401
    assert at_b.json() == {"detail": "Invalid access token"}
    assert at_b.headers["www-authenticate"] == (
        f'Bearer error="invalid_token", resource_metadata="{ORIGIN}{METADATA_B}"'
    )


def test_a_token_for_mount_b_is_rejected_at_mount_a(auth_client_factory, mounts, idp):
    client = auth_client_factory(build_app())
    with client:
        at_b = _post(client, PATH_B, _token_b(idp))
        at_a = _post(client, PATH_A, _token_b(idp))

    assert at_b.status_code == 200
    assert at_a.status_code == 401
    assert at_a.headers["www-authenticate"] == (
        f'Bearer error="invalid_token", resource_metadata="{ORIGIN}{METADATA_A}"'
    )


def test_a_subject_listed_only_for_mount_a_is_forbidden_at_mount_b(
    auth_client_factory, mounts, idp
):
    # The audience is mount B's, so only the allowlist can refuse it.
    token = idp.mint(aud=RESOURCE_B, sub=SUBJECT_A)
    client = auth_client_factory(build_app())
    with client:
        at_b = _post(client, PATH_B, token)
        at_a = _post(client, PATH_A, idp.mint(aud=RESOURCE_A, sub=SUBJECT_A))

    assert at_b.status_code == 403
    assert at_b.json() == {"detail": "Subject is not allowed"}
    assert "www-authenticate" not in at_b.headers
    assert at_a.status_code == 200


def test_a_token_that_lists_both_resources_is_accepted_by_both_mounts(
    auth_client_factory, mounts, idp
):
    # ``aud`` may be a list; the wall is the allowlist then.
    mounts[1].external_auth.allowed_subjects = [SUBJECT_A, SUBJECT_B]
    token = idp.mint(aud=[RESOURCE_A, RESOURCE_B], sub=SUBJECT_A)
    client = auth_client_factory(build_app())
    with client:
        statuses = [_post(client, path, token).status_code for path in (PATH_A, PATH_B)]

    assert statuses == [200, 200]


def test_each_mount_runs_the_app_its_own_factory_built(
    auth_client_factory, mounts, idp
):
    mounts[0].params = {"shop": "takamine"}
    mounts[1].params = {"shop": "ginza"}
    client = auth_client_factory(build_app())
    with client:
        at_a = _post(client, PATH_A, _token_a(idp)).json()
        at_b = _post(client, PATH_B, _token_b(idp)).json()

    assert (at_a["mount"], at_a["params"]) == ("a", {"shop": "takamine"})
    assert (at_b["mount"], at_b["params"]) == ("b", {"shop": "ginza"})


# --- metadata and challenge -----------------------------------------------------


def test_each_mount_publishes_its_own_metadata(auth_client_factory, mounts, idp):
    client = auth_client_factory(build_app())
    with client:
        a = client.get(METADATA_A)
        b = client.get(METADATA_B)
        default = client.get("/.well-known/oauth-protected-resource/mcp")
        root = client.get("/.well-known/oauth-protected-resource")
        schema = client.get("/openapi.json").json()

    assert a.status_code == b.status_code == 200
    assert a.headers["cache-control"] == "public, max-age=300"
    assert a.json() == {
        "resource": RESOURCE_A,
        "authorization_servers": [idp.issuer],
        "bearer_methods_supported": ["header"],
    }
    assert b.json()["resource"] == RESOURCE_B
    assert default.status_code == 404
    assert root.status_code == 404
    for path in (PATH_A, PATH_B, METADATA_A, METADATA_B):
        assert path not in schema["paths"]


@pytest.mark.parametrize(
    ("path", "metadata"), [(PATH_A, METADATA_A), (PATH_B, METADATA_B)]
)
def test_an_anonymous_request_gets_the_challenge_of_its_own_mount(
    auth_client_factory, mounts, path, metadata
):
    mounts[0].external_auth.required_scopes = ["mcp:a"]
    client = auth_client_factory(build_app())
    with client:
        response = _post(client, path)

    assert response.status_code == 401
    expected = f'Bearer resource_metadata="{ORIGIN}{metadata}"'
    if path == PATH_A:
        expected += ', scope="mcp:a"'
    assert response.headers["www-authenticate"] == expected


def test_a_missing_required_scope_gets_the_challenge_of_its_own_mount(
    auth_client_factory, mounts, idp
):
    mounts[1].external_auth.required_scopes = ["mcp:b"]
    client = auth_client_factory(build_app())
    with client:
        response = _post(client, PATH_B, _token_b(idp, scope="openid"))

    assert response.status_code == 403
    assert response.headers["www-authenticate"] == (
        'Bearer error="insufficient_scope", scope="mcp:b", '
        f'resource_metadata="{ORIGIN}{METADATA_B}"'
    )


# --- paths ----------------------------------------------------------------------


@pytest.mark.parametrize("suffix", ["", "/"])
def test_the_exact_path_and_the_slashed_path_are_served_without_a_redirect(
    auth_client_factory, mounts, idp, suffix
):
    client = auth_client_factory(build_app())
    with client:
        at_a = _post(client, PATH_A + suffix, _token_a(idp))
        at_b = _post(client, PATH_B + suffix, _token_b(idp))
        anonymous = _post(client, PATH_B + suffix)

    assert at_a.status_code == 200
    assert at_b.status_code == 200
    assert anonymous.status_code == 401


def test_other_methods_on_the_exact_path_reach_the_guard(
    auth_client_factory, mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        anonymous_get = client.get(PATH_A, follow_redirects=False)
        anonymous_delete = client.delete(PATH_B, follow_redirects=False)
        authorized_get = client.get(
            PATH_A,
            headers={"Authorization": f"Bearer {_token_a(idp)}"},
            follow_redirects=False,
        )

    assert anonymous_get.status_code == 401
    assert anonymous_delete.status_code == 401
    assert authorized_get.status_code == 200
    assert authorized_get.json()["method"] == "GET"


def test_the_default_mount_still_works_next_to_the_extra_mounts(
    auth_client_factory, mounts
):
    client = auth_client_factory(build_app())
    with client:
        admin = create_test_user_with_role(
            client, email="default-mount-admin@example.com", role="admin"
        )
        response = authenticated_request(
            client,
            "POST",
            "/mcp",
            admin["access_token"],
            json=INIT_BODY,
            headers=dict(MCP_HEADERS),
        )

    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"


# --- admin tokens ---------------------------------------------------------------


def test_a_mount_that_accepts_admin_tokens_takes_an_admin_token(
    auth_client_factory, mounts
):
    client = auth_client_factory(build_app())
    with client:
        admin = create_test_user_with_role(
            client, email="mount-a-admin@example.com", role="admin"
        )
        response = authenticated_request(
            client,
            "POST",
            PATH_A,
            admin["access_token"],
            json=INIT_BODY,
            headers=dict(MCP_HEADERS),
        )

    assert response.status_code == 200
    assert response.json()["principal"] == {
        "kind": "admin",
        "issuer": config.auth.access_token_issuer,
        "subject": str(admin["user"]["id"]),
        "mount": "a",
    }


def test_a_mount_that_refuses_admin_tokens_answers_401_with_its_own_challenge(
    auth_client_factory, mounts, monkeypatch
):
    resolved = []

    async def resolve(request, **kwargs):
        resolved.append(request)
        raise AssertionError("an admin token must not be resolved at this mount")

    monkeypatch.setattr("fast_domain.auth.streaming.resolve_stream_auth_user", resolve)
    client = auth_client_factory(build_app())
    with client:
        admin = create_test_user_with_role(
            client, email="mount-b-admin@example.com", role="admin"
        )
        by_bearer = authenticated_request(
            client,
            "POST",
            PATH_B,
            admin["access_token"],
            json=INIT_BODY,
            headers=dict(MCP_HEADERS),
        )
        # The login response set a cookie too; only a bearer is sent here.
        by_cookie = _post(client, PATH_B)
        anonymous = _post(client, PATH_B)
        client.cookies.clear()
        anonymous_without_cookie = _post(client, PATH_B)

    for response in (by_bearer, by_cookie, anonymous, anonymous_without_cookie):
        assert response.status_code == 401
        assert response.json() == {"detail": "Authentication required"}
        assert response.headers["www-authenticate"] == (
            f'Bearer resource_metadata="{ORIGIN}{METADATA_B}"'
        )
    assert resolved == []


def test_a_mount_without_external_auth_takes_admin_tokens_only(
    auth_client_factory, ai_enabled, monkeypatch, idp
):
    plain = McpMount(name="plain", path="/plain/mcp", app_factory=PROBE)
    monkeypatch.setattr(config.ai, "mounts", [plain])
    client = auth_client_factory(build_app())
    with client:
        anonymous = _post(client, "/plain/mcp")
        external = _post(client, "/plain/mcp", idp.mint())
        admin = create_test_user_with_role(
            client, email="plain-mount-admin@example.com", role="admin"
        )
        by_admin = authenticated_request(
            client,
            "POST",
            "/plain/mcp",
            admin["access_token"],
            json=INIT_BODY,
            headers=dict(MCP_HEADERS),
        )
        metadata = client.get("/.well-known/oauth-protected-resource/plain/mcp")

    for refused in (anonymous, external):
        assert refused.status_code == 401
        assert "www-authenticate" not in refused.headers
    assert by_admin.status_code == 200
    assert by_admin.json()["principal"]["mount"] == "plain"
    assert metadata.status_code == 404


def test_a_mount_that_refuses_admin_tokens_still_takes_its_external_token(
    auth_client_factory, mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        response = _post(client, PATH_B, _token_b(idp))

    assert response.status_code == 200


# --- the principal --------------------------------------------------------------


def test_the_mounted_app_reads_the_verified_issuer_and_subject(
    auth_client_factory, mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        at_a = _post(client, PATH_A, _token_a(idp)).json()
        at_b = _post(client, PATH_B, _token_b(idp)).json()

    assert at_a["principal"] == {
        "kind": "external",
        "issuer": idp.issuer,
        "subject": SUBJECT_A,
        "mount": "a",
    }
    assert at_b["principal"] == {
        "kind": "external",
        "issuer": idp.issuer,
        "subject": SUBJECT_B,
        "mount": "b",
    }


def test_the_principal_never_carries_over_to_the_next_request(
    auth_client_factory, mounts, idp
):
    mounts[0].external_auth.allowed_subjects = [SUBJECT_A, SUBJECT_B]
    client = auth_client_factory(build_app())
    with client:
        subjects = [
            _post(client, PATH_A, idp.mint(aud=RESOURCE_A, sub=subject)).json()[
                "principal"
            ]["subject"]
            for subject in (SUBJECT_A, SUBJECT_B, SUBJECT_A)
        ]

    assert subjects == [SUBJECT_A, SUBJECT_B, SUBJECT_A]


def test_the_default_mount_sets_the_principal_too(
    auth_client_factory, mounts, idp, monkeypatch
):
    from tests.fixtures.ai_mount_factories import create_probe_mount

    probe_mount = McpMount(name="default-probe", path="/", app_factory=PROBE)
    monkeypatch.setattr(
        "fast_domain.ai.api.create_default_mount",
        lambda: create_probe_mount(probe_mount),
    )
    default = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=ORIGIN + "/mcp",
        allowed_subjects=[SUBJECT_A],
    )
    monkeypatch.setattr(config.ai, "external_auth", default)
    client = auth_client_factory(build_app())
    with client:
        external = _post(client, "/mcp", idp.mint(aud=ORIGIN + "/mcp", sub=SUBJECT_A))
        admin = create_test_user_with_role(
            client, email="default-principal-admin@example.com", role="admin"
        )
        client.cookies.clear()
        by_admin = authenticated_request(
            client,
            "POST",
            "/mcp",
            admin["access_token"],
            json=INIT_BODY,
            headers=dict(MCP_HEADERS),
        )

    assert external.json()["principal"] == {
        "kind": "external",
        "issuer": idp.issuer,
        "subject": SUBJECT_A,
        "mount": "default",
    }
    assert by_admin.json()["principal"]["kind"] == "admin"
    assert by_admin.json()["principal"]["mount"] == "default"


def test_the_default_mount_starts_first_stops_last_and_starts_again(
    auth_client_factory, mounts, idp, monkeypatch, lifespan_events
):
    from tests.fixtures.ai_mount_factories import create_probe_mount

    probe_mount = McpMount(name="default-probe", path="/", app_factory=PROBE)
    monkeypatch.setattr(
        "fast_domain.ai.api.create_default_mount",
        lambda: create_probe_mount(probe_mount),
    )
    default = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=ORIGIN + "/mcp",
        allowed_subjects=[SUBJECT_A],
    )
    monkeypatch.setattr(config.ai, "external_auth", default)
    token = idp.mint(aud=ORIGIN + "/mcp", sub=SUBJECT_A)
    client = auth_client_factory(build_app())

    with client:
        first = _post(client, "/mcp", token)
    stopped = _post(client, "/mcp", token)
    with client:
        second = _post(client, "/mcp", token)

    # The default factory runs at every start: its lifespan is entered before
    # the extra mounts and left after them.
    one_start = [
        ("enter", "default-probe"),
        ("enter", "a"),
        ("enter", "b"),
        ("exit", "b"),
        ("exit", "a"),
        ("exit", "default-probe"),
    ]
    assert lifespan_events == one_start * 2
    assert [first.status_code, stopped.status_code, second.status_code] == [
        200,
        503,
        200,
    ]
    assert stopped.content == b'{"detail":"MCP server is not running"}'


# --- a server built with MCPServer ----------------------------------------------


def test_a_mount_built_by_the_factory_serves_the_instructions_of_its_server(
    auth_client_factory, mcpserver_mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        at_a = _post(client, PATH_A, _token_a(idp))
        at_b = _post(client, PATH_B, _token_b(idp))

    assert at_a.status_code == at_b.status_code == 200
    assert at_a.json()["result"]["instructions"] == "Instructions for shop a"
    assert at_a.json()["result"]["serverInfo"]["name"] == "shop-a"
    assert at_b.json()["result"]["instructions"] == "Instructions for shop b"


def test_a_mount_built_by_the_factory_serves_the_resources_of_its_server(
    auth_client_factory, mcpserver_mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        listed = _rpc(client, PATH_A, _token_a(idp), "resources/list")
        read = _rpc(
            client, PATH_B, _token_b(idp), "resources/read", {"uri": "shop://name"}
        )

    assert listed.status_code == 200
    assert [r["uri"] for r in listed.json()["result"]["resources"]] == ["shop://name"]
    assert read.json()["result"]["contents"][0]["text"] == "b"


def test_a_tool_reads_the_principal_from_the_request_the_sdk_passes_to_it(
    auth_client_factory, mcpserver_mounts, idp
):
    client = auth_client_factory(build_app())
    with client:
        response = _rpc(
            client,
            PATH_B,
            _token_b(idp),
            "tools/call",
            {"name": "whoami", "arguments": {}},
        )

    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] is False
    assert result["structuredContent"] == {
        "kind": "external",
        "issuer": idp.issuer,
        "subject": SUBJECT_B,
        "mount": "b",
    }


def test_the_sdk_default_transport_security_refuses_the_public_host(
    auth_client_factory, mcpserver_mounts, idp
):
    # Why the recipe passes ``transport_security``: ``streamable_http_app()``
    # defaults to host 127.0.0.1 and then allows loopback Host headers only.
    mcpserver_mounts[0].params["security"] = "sdk-default"
    client = auth_client_factory(build_app())
    with client:
        refused = _post(client, PATH_A, _token_a(idp))
        allowed = _post(client, PATH_B, _token_b(idp))

    assert refused.status_code == 421
    assert allowed.status_code == 200


# --- lifespans ------------------------------------------------------------------


def test_the_lifespan_of_each_mount_runs_with_the_app(
    auth_client_factory, mounts, lifespan_events
):
    client = auth_client_factory(build_app())

    assert lifespan_events == []
    with client:
        assert lifespan_events == [("enter", "a"), ("enter", "b")]
    assert lifespan_events == [
        ("enter", "a"),
        ("enter", "b"),
        ("exit", "b"),
        ("exit", "a"),
    ]


def test_the_lifespan_of_an_mcpserver_runs_with_the_app(
    auth_client_factory, mcpserver_mounts, lifespan_events
):
    client = auth_client_factory(build_app())
    with client:
        assert lifespan_events == [("enter", "a"), ("enter", "b")]
    assert lifespan_events[2:] == [("exit", "b"), ("exit", "a")]


def test_a_mount_answers_503_after_its_lifespan_has_ended(
    auth_client_factory, mounts, idp
):
    client = auth_client_factory(build_app())

    with client:
        during = _post(client, PATH_A, _token_a(idp))
    after = [
        _post(client, PATH_A, _token_a(idp)),
        _post(client, PATH_B, _token_b(idp)),
    ]
    anonymous = _post(client, PATH_A)

    assert during.status_code == 200
    assert [response.status_code for response in after] == [503, 503]
    # The guard stays in front of a stopped mount: 503 is for authorized callers.
    assert anonymous.status_code == 401


def test_a_second_start_of_the_app_builds_the_mounts_again(
    auth_client_factory, mcpserver_mounts, idp, lifespan_events
):
    # A session manager runs once; the factory therefore runs at every start.
    app = build_app()
    client = auth_client_factory(app)
    with client:
        first = _post(client, PATH_A, _token_a(idp))
    with client:
        second = _post(client, PATH_A, _token_a(idp))

    assert first.status_code == second.status_code == 200
    assert lifespan_events.count(("enter", "a")) == 2
    assert [path for path in _mount_paths(app) if path == PATH_A] == [PATH_A]


def test_a_failing_factory_fails_startup_before_any_lifespan_starts(
    auth_client_factory, mounts, lifespan_events
):
    mounts[1].app_factory = f"{FACTORIES}:create_failing_mount"
    client = auth_client_factory(build_app())

    with pytest.raises(RuntimeError, match=r"MCP mount 'b': .*create_failing_mount"):
        with client:
            pytest.fail("startup must fail")

    assert lifespan_events == []


def test_a_lifespan_that_fails_to_start_leaves_the_mounts_started_before_it(
    auth_client_factory, mounts, lifespan_events, caplog
):
    mounts[1].app_factory = f"{FACTORIES}:create_mount_with_a_failing_lifespan"
    client = auth_client_factory(build_app())

    # The default session manager's task group wraps the error in a group.
    with pytest.raises(Exception):
        with client:
            pytest.fail("startup must fail")

    assert lifespan_events == [("enter", "a"), ("exit", "a")]
    assert "The lifespan of MCP mount 'b' failed to start" in caplog.text


# --- log lines ------------------------------------------------------------------


def test_the_log_lines_of_an_extra_mount_carry_its_name(
    auth_client_factory, mounts, idp, guard_log
):
    client = auth_client_factory(build_app())
    with client:
        _post(client, PATH_A, _token_a(idp))
        _post(client, PATH_B, _token_a(idp))
        _post(client, PATH_B, idp.mint(aud=RESOURCE_B, sub=SUBJECT_A))
        _post(client, PATH_B, "not-a-jwt")
        _post(client, PATH_B, idp.mint(iss="https://other.example.test/"))

    lines = _messages(guard_log)
    assert (
        f"MCP external token accepted: iss={idp.issuer} sub={SUBJECT_A} mount=a"
        in lines
    )
    audience = [line for line in lines if "(audience)" in line]
    assert len(audience) == 1
    assert audience[0].endswith(f"configured resource='{RESOURCE_B}' mount=b")
    assert (
        f"MCP external token rejected: subject_not_allowed (sub='{SUBJECT_A}') mount=b"
        in lines
    )
    assert any(
        line.startswith("MCP bearer token rejected: it is not a JWT")
        and line.endswith(" mount=b")
        for line in lines
    )
    other_issuer = [line for line in lines if "another issuer" in line]
    assert len(other_issuer) == 1
    assert "this mount accepts external tokens only" in other_issuer[0]
    assert other_issuer[0].endswith(" mount=b")
    assert all(line.endswith(" mount=a") or line.endswith(" mount=b") for line in lines)


def test_the_transport_log_line_of_an_extra_mount_carries_its_name(
    auth_client_factory, mcpserver_mounts, idp, guard_log
):
    client = auth_client_factory(build_app())
    with client:
        response = _post(
            client, PATH_A, _token_a(idp), headers={"Accept": "text/plain"}
        )

    assert response.status_code == 406
    lines = [line for line in _messages(guard_log) if "MCP transport answered" in line]
    assert len(lines) == 1
    assert lines[0].startswith("MCP transport answered 406 to ")
    assert lines[0].endswith(", session_id=absent mount=a")


def test_the_transport_log_line_of_an_extra_mount_carries_its_name_for_an_admin_token(
    auth_client_factory, mcpserver_mounts, guard_log
):
    # The guard hands the request to the transport log from two places (the
    # external token path and the admin token path); both must name the mount.
    client = auth_client_factory(build_app())
    with client:
        admin = create_test_user_with_role(
            client, email="mount-a-transport-admin@example.com", role="admin"
        )
        response = authenticated_request(
            client,
            "POST",
            PATH_A,
            admin["access_token"],
            json=INIT_BODY,
            headers={"Accept": "text/plain"},
            follow_redirects=False,
        )

    assert response.status_code == 406
    lines = [line for line in _messages(guard_log) if "MCP transport answered" in line]
    assert len(lines) == 1
    assert lines[0].startswith("MCP transport answered 406 to ")
    assert lines[0].endswith(", session_id=absent mount=a")


def test_the_log_lines_of_the_default_mount_keep_their_text(
    auth_client_factory, mounts, idp, guard_log, monkeypatch
):
    default = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=ORIGIN + "/mcp",
        allowed_subjects=[SUBJECT_A],
    )
    monkeypatch.setattr(config.ai, "external_auth", default)
    client = auth_client_factory(build_app())
    with client:
        _post(client, "/mcp", idp.mint(aud=ORIGIN + "/mcp", sub=SUBJECT_A))
        _post(client, "/mcp", idp.mint(aud=RESOURCE_A, sub=SUBJECT_A))
        _post(
            client,
            "/mcp",
            idp.mint(aud=ORIGIN + "/mcp", sub=SUBJECT_A),
            headers={"Accept": "text/plain"},
        )

    lines = _messages(guard_log)
    assert f"MCP external token accepted: iss={idp.issuer} sub={SUBJECT_A}" in lines
    assert any("(audience)" in line for line in lines)
    assert any(line.startswith("MCP transport answered 406") for line in lines)
    assert not [line for line in lines if "mount=" in line]


# --- setup ----------------------------------------------------------------------


def _mount_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.router.routes if isinstance(route, Mount)]


def _route_paths(app: FastAPI) -> list[str]:
    return [getattr(route, "path", None) for route in app.router.routes]


def test_setup_registers_each_mount_once(mounts):
    app = FastAPI()

    setup_ai_feature(app, config)
    setup_ai_feature(app, config)

    exact_routes = [
        route.path for route in app.router.routes if not isinstance(route, Mount)
    ]
    assert _mount_paths(app).count(PATH_A) == 1
    assert _mount_paths(app).count(PATH_B) == 1
    assert exact_routes.count(PATH_A) == 1
    assert exact_routes.count(PATH_B) == 1
    assert exact_routes.count(METADATA_A) == 1
    assert exact_routes.count(METADATA_B) == 1


def test_setup_does_not_call_a_factory(mounts, lifespan_events):
    # The factories run at startup (ai_lifespan), not when the app is set up.
    setup_ai_feature(FastAPI(), config)

    assert lifespan_events == []


def test_setup_registers_no_metadata_route_for_a_mount_without_external_auth(
    ai_enabled, monkeypatch, idp
):
    monkeypatch.setattr(
        config.ai,
        "mounts",
        [McpMount(name="a", path=PATH_A, app_factory=PROBE)],
    )
    app = FastAPI()

    setup_ai_feature(app, config)

    assert PATH_A in _mount_paths(app)
    assert not [p for p in _route_paths(app) if "oauth-protected-resource" in str(p)]


def test_setup_rejects_colliding_mounts_before_it_mounts_anything(mounts, idp):
    mounts.append(_mount(idp, "c", PATH_A, SUBJECT_A))
    app = FastAPI()

    with pytest.raises(RuntimeError) as exc_info:
        setup_ai_feature(app, config)

    message = str(exc_info.value)
    assert "Invalid config.ai.mounts: " in message
    assert "mount 'a' and mount 'c' use the same path '/stores/a/mcp'" in message
    assert "mount 'a' and mount 'c' use the same external_auth.resource" in message
    assert _mount_paths(app) == []
    assert not [p for p in _route_paths(app) if "oauth-protected-resource" in str(p)]


def test_startup_fails_for_colliding_resources(auth_client_factory, mounts):
    mounts[1].external_auth.resource = RESOURCE_A

    client = auth_client_factory(build_app())
    with pytest.raises(RuntimeError, match="mount 'a' and mount 'b'"):
        with client:
            pytest.fail("startup must fail")


def test_the_default_config_has_no_extra_mounts(ai_enabled):
    assert config.ai.mounts == []

    app = FastAPI()
    setup_ai_feature(app, config)

    assert _mount_paths(app) == [config.ai.mount_path]
