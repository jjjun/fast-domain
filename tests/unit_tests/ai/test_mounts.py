"""Unit tests for the extra MCP mounts: factory loading, start, principal, guard."""

from __future__ import annotations

import dataclasses
from contextlib import AsyncExitStack, asynccontextmanager
from types import SimpleNamespace

import pytest

# The ai feature requires the optional `ai` extra (mcp): importing
# fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from fast_domain.ai import McpPrincipal, get_mcp_principal
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp, _set_principal
from fast_domain.ai.api.mounts import (
    BuiltMount,
    MountSlot,
    build_mount_app,
    start_extra_mounts,
)
from fast_domain.ai.config import McpExternalAuthConfig, McpMount

FACTORIES = "tests.fixtures.ai_mount_factories"
FACTORY = f"{FACTORIES}:create_probe_mount"


def _bundle(path: str, *, host: str = "api.example.test", **overrides):
    values = {
        "issuer": "https://idp.example.test/",
        "jwks_url": "https://idp.example.test/.well-known/jwks.json",
        "resource": f"https://{host}{path}",
        "allowed_subjects": ["idp|operator"],
    }
    values.update(overrides)
    return McpExternalAuthConfig(**values)


def _mount(name: str, path: str, **overrides) -> McpMount:
    values = {
        "name": name,
        "path": path,
        "app_factory": FACTORY,
        "external_auth": _bundle(path),
    }
    values.update(overrides)
    return McpMount(**values)


# --- factory loading ----------------------------------------------------------


def test_build_mount_app_returns_the_app_and_the_lifespan_of_the_factory():
    mount = _mount("a", "/a/mcp", params={"shop": "a"})

    asgi_app, lifespan = build_mount_app(mount)

    assert callable(asgi_app)
    assert hasattr(lifespan, "__aenter__")


def test_build_mount_app_passes_the_mount_to_the_factory():
    mount = _mount("a", "/a/mcp", params={"shop": "takamine"})

    with pytest.raises(RuntimeError) as exc_info:
        build_mount_app(
            dataclasses.replace(mount, app_factory=f"{FACTORIES}:create_failing_mount")
        )

    assert "ValueError: the shop is not configured" in str(exc_info.value)


@pytest.mark.parametrize(
    ("app_factory", "expected"),
    [
        ("tests.fixtures.no_such_module:create", "cannot import the module"),
        (f"{FACTORIES}:no_such_function", "is not a callable"),
        (f"{FACTORIES}:not_a_callable", "is not a callable"),
        (f"{FACTORIES}:create_failing_mount", "raised ValueError"),
        (
            f"{FACTORIES}:create_mount_without_a_pair",
            "must return (asgi_app, lifespan)",
        ),
        (
            f"{FACTORIES}:create_mount_with_a_plain_lifespan",
            "must return (asgi_app, lifespan)",
        ),
        (
            f"{FACTORIES}:create_mount_with_a_non_callable_app",
            "must return (asgi_app, lifespan)",
        ),
        (f"{FACTORIES}:create_mount_as_a_coroutine", "not a coroutine function"),
    ],
)
def test_a_bad_factory_fails_with_a_message_that_names_the_mount(app_factory, expected):
    mount = _mount("takamine", "/a/mcp", app_factory=app_factory)

    with pytest.raises(RuntimeError) as exc_info:
        build_mount_app(mount)

    message = str(exc_info.value)
    assert message.startswith("MCP mount 'takamine': ")
    assert expected in message
    assert app_factory in message


async def test_an_extra_mount_answers_503_until_its_app_is_set():
    sent = []

    async def send(message):
        sent.append(message)

    entry = MountSlot()
    await entry({"type": "http"}, None, send)

    assert sent[0]["status"] == 503

    calls = []

    async def app(scope, receive, send):
        calls.append(scope)

    entry.app = app
    await entry({"type": "http"}, None, send)

    assert calls == [{"type": "http"}]


async def test_a_mount_stops_serving_before_its_lifespan_is_left():
    # Otherwise a request could reach a server that is shutting down.
    entry = MountSlot()
    app = SimpleNamespace(state=SimpleNamespace(ai_mounts={"a": entry}))
    seen = []

    async def asgi_app(scope, receive, send):
        pass

    @asynccontextmanager
    async def lifespan():
        seen.append(("enter", entry.app))
        yield
        seen.append(("exit", entry.app))

    built = [BuiltMount(_mount("a", "/shops/a"), asgi_app, lifespan())]
    async with AsyncExitStack() as stack:
        await start_extra_mounts(app, built, stack)
        assert entry.app is asgi_app

    assert seen == [("enter", None), ("exit", None)]
    assert entry.app is None


# --- principal ----------------------------------------------------------------


def test_the_principal_is_a_frozen_dataclass():
    principal = McpPrincipal(
        kind="external", issuer="https://idp.example.test/", subject="s", mount="a"
    )

    with pytest.raises(dataclasses.FrozenInstanceError):
        principal.subject = "other"
    assert [field.name for field in dataclasses.fields(principal)] == [
        "kind",
        "issuer",
        "subject",
        "mount",
    ]


def test_get_mcp_principal_reads_the_scope_state():
    principal = McpPrincipal(kind="admin", issuer=None, subject="7", mount="default")

    assert get_mcp_principal({"state": {"mcp_principal": principal}}) is principal


@pytest.mark.parametrize(
    "scope",
    [
        {},
        {"state": None},
        {"state": {}},
        {"state": {"mcp_principal": "someone"}},
        {"state": {"mcp_principal": {"subject": "s"}}},
    ],
)
def test_get_mcp_principal_ignores_anything_that_is_not_a_principal(scope):
    assert get_mcp_principal(scope) is None


def test_the_guard_never_writes_the_principal_into_a_shared_state_dict():
    # A server may hand the same state dict to several request scopes. The guard
    # replaces the dict instead of writing into it, so one request's principal
    # can neither leak into another scope nor survive as a stale value.
    shared = {"lifespan_value": 1}
    first_scope = {"state": shared}
    second_scope = {"state": shared}
    first = McpPrincipal(kind="external", issuer="i", subject="first", mount="a")
    second = McpPrincipal(kind="external", issuer="i", subject="second", mount="a")

    _set_principal(first_scope, first)
    _set_principal(second_scope, second)

    assert shared == {"lifespan_value": 1}
    assert get_mcp_principal(first_scope) is first
    assert get_mcp_principal(second_scope) is second
    assert first_scope["state"]["lifespan_value"] == 1


def test_the_guard_sets_the_principal_on_a_scope_without_state():
    scope = {}
    principal = McpPrincipal(kind="admin", issuer=None, subject="7", mount="default")

    _set_principal(scope, principal)

    assert get_mcp_principal(scope) is principal


# --- guard constructor --------------------------------------------------------


def test_the_guard_refuses_to_drop_admin_tokens_without_external_auth():
    with pytest.raises(ValueError, match="accept_admin_tokens=False requires"):
        AuthGuardASGIApp(lambda scope, receive, send: None, accept_admin_tokens=False)


def test_the_guard_defaults_are_those_of_the_default_mount():
    guard = AuthGuardASGIApp(lambda scope, receive, send: None)

    assert guard.mount_name is None
    assert guard.accept_admin_tokens is True
