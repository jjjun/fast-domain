"""Unit tests for the extra MCP mounts: validation, factory loading, principal."""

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
    mount_problems,
    start_extra_mounts,
    validate_mounts,
)
from fast_domain.ai.config import AiConfig, McpExternalAuthConfig, McpMount

FACTORIES = "tests.fixtures.ai_mount_factories"
FACTORY = f"{FACTORIES}:create_probe_mount"
FAST_DOMAIN_ISSUER = "https://fast-domain.example.test/"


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


def _cfg(*mounts, mount_path: str = "/mcp", external_auth=None):
    return SimpleNamespace(
        ai=AiConfig(
            mount_path=mount_path,
            external_auth=external_auth,
            mounts=list(mounts),
        ),
        auth=SimpleNamespace(
            access_token_issuer=FAST_DOMAIN_ISSUER,
            is_production_env=lambda exec_env: exec_env == "production",
        ),
        exec_env="dev",
    )


def _problems(*mounts, **kwargs) -> list[str]:
    return mount_problems(_cfg(*mounts, **kwargs))


# --- valid configurations -----------------------------------------------------


def test_no_mounts_is_valid_without_reading_anything_else():
    assert mount_problems(SimpleNamespace(ai=AiConfig())) == []


def test_two_distinct_mounts_are_valid():
    assert _problems(_mount("a", "/stores/a/mcp"), _mount("b", "/stores/b/mcp")) == []


def test_a_sibling_whose_name_starts_the_same_is_not_a_prefix():
    # "/stores/a/mcp2" starts with the characters of "/stores/a/mcp" but is not
    # below it: only a path-segment prefix collides.
    assert _problems(_mount("a", "/stores/a/mcp"), _mount("b", "/stores/a/mcp2")) == []
    assert _problems(_mount("a", "/mcp2")) == []


def test_a_mount_without_external_auth_is_valid_when_admin_tokens_are_accepted():
    assert _problems(_mount("a", "/a/mcp", external_auth=None)) == []


def test_mount_defaults_accept_admin_tokens_and_have_no_params():
    mount = McpMount(name="a", path="/a/mcp", app_factory=FACTORY)

    assert mount.external_auth is None
    assert mount.accept_admin_tokens is True
    assert mount.params == {}
    assert AiConfig().mounts == []


# --- name ---------------------------------------------------------------------


def test_an_empty_name_is_rejected():
    problems = _problems(_mount("", "/a/mcp"))

    assert problems == ["config.ai.mounts[0] name must be a non-empty string"]


def test_the_default_mount_name_is_reserved():
    problems = _problems(_mount("default", "/a/mcp"))

    assert len(problems) == 1
    assert "'default' is reserved" in problems[0]


def test_duplicate_names_are_reported_with_both_mounts():
    problems = _problems(
        _mount("shop", "/a/mcp"),
        _mount("other", "/b/mcp"),
        _mount("shop", "/c/mcp"),
    )

    assert problems == [
        "mount 'shop' (config.ai.mounts[0]) and mount 'shop' (config.ai.mounts[2]) "
        "have the same name 'shop'"
    ]


# --- path ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["a/mcp", "", "/", "//", "/a b/mcp", "/a/mcp?x=1", "/a/{id}/mcp", "/a#b"]
)
def test_an_invalid_path_is_rejected(path):
    problems = _problems(_mount("a", path, external_auth=None))

    assert len(problems) == 1
    assert "path" in problems[0]
    assert "'a'" in problems[0]


def test_equal_paths_name_both_mounts():
    problems = _problems(_mount("alpha", "/x/mcp"), _mount("beta", "/x/mcp"))

    assert problems == [
        "mount 'alpha' and mount 'beta' use the same path '/x/mcp'",
        "mount 'alpha' and mount 'beta' use the same external_auth.resource "
        "'https://api.example.test/x/mcp'",
    ]


def test_paths_are_compared_without_a_trailing_slash():
    problems = _problems(
        _mount("alpha", "/x/mcp", external_auth=None),
        _mount("beta", "/x/mcp/", external_auth=None),
    )

    assert problems == ["mount 'alpha' and mount 'beta' use the same path '/x/mcp'"]


@pytest.mark.parametrize(
    ("outer", "inner"), [("/stores", "/stores/a/mcp"), ("/stores/a/mcp", "/stores")]
)
def test_a_path_segment_prefix_collides_in_both_directions(outer, inner):
    problems = _problems(
        _mount("alpha", outer, external_auth=None),
        _mount("beta", inner, external_auth=None),
    )

    assert len(problems) == 1
    assert "mount 'alpha'" in problems[0]
    assert "mount 'beta'" in problems[0]
    assert "path-segment prefix" in problems[0]


@pytest.mark.parametrize("path", ["/mcp", "/mcp/", "/mcp/shops/a"])
def test_a_path_that_collides_with_the_default_mount_names_it(path):
    problems = _problems(_mount("alpha", path, external_auth=None))

    assert any(
        "mount 'alpha'" in problem
        and "the default mount (config.ai.mount_path)" in problem
        for problem in problems
    )


def test_a_root_default_mount_collides_with_every_extra_mount():
    problems = _problems(_mount("alpha", "/x/mcp", external_auth=None), mount_path="/")

    assert len(problems) == 1
    assert "the default mount (config.ai.mount_path)" in problems[0]
    assert "mount 'alpha'" in problems[0]


def test_a_path_above_a_custom_default_mount_path_collides():
    problems = _problems(
        _mount("alpha", "/internal", external_auth=None), mount_path="/internal/mcp"
    )

    assert len(problems) == 1
    assert "'/internal'" in problems[0]
    assert "'/internal/mcp'" in problems[0]


# --- other fields -------------------------------------------------------------


@pytest.mark.parametrize(
    "app_factory", ["", "no_colon", ":function", "package.module:"]
)
def test_app_factory_must_be_module_colon_function(app_factory):
    problems = _problems(_mount("a", "/a/mcp", app_factory=app_factory))

    assert len(problems) == 1
    assert "app_factory" in problems[0]
    assert "'package.module:function'" in problems[0]


@pytest.mark.parametrize("params", [{"shop": 1}, {1: "shop"}, ["shop"], None])
def test_params_must_map_strings_to_strings(params):
    problems = _problems(_mount("a", "/a/mcp", params=params))

    assert problems == ["mount 'a' params must be a dict of str to str"]


def test_refusing_admin_tokens_requires_external_auth():
    problems = _problems(
        _mount("a", "/a/mcp", external_auth=None, accept_admin_tokens=False)
    )

    assert problems == ["mount 'a' accept_admin_tokens=False requires external_auth"]


def test_a_bundle_that_fails_validate_is_reported_under_its_mount():
    problems = _problems(
        _mount("a", "/a/mcp", external_auth=_bundle("/a/mcp", allowed_subjects=[]))
    )

    assert problems == ["mount 'a' external_auth: allowed_subjects must not be empty"]


def test_every_bundle_problem_is_reported():
    broken = _bundle("/a/mcp", issuer="http://idp.example.test/", allowed_subjects=[])
    problems = _problems(_mount("a", "/a/mcp", external_auth=broken))

    assert len(problems) == 2
    assert all(problem.startswith("mount 'a' external_auth: ") for problem in problems)


def test_a_bundle_issuer_equal_to_the_fast_domain_issuer_is_rejected():
    problems = _problems(
        _mount(
            "a", "/a/mcp", external_auth=_bundle("/a/mcp", issuer=FAST_DOMAIN_ISSUER)
        )
    )

    assert problems == [
        "mount 'a' external_auth: issuer must differ from "
        "config.auth.access_token_issuer"
    ]


def test_the_resource_path_must_equal_the_mount_path():
    problems = _problems(_mount("a", "/a/mcp", external_auth=_bundle("/elsewhere/mcp")))

    assert problems == [
        "mount 'a' external_auth.resource path '/elsewhere/mcp' must equal the "
        "mount path '/a/mcp'"
    ]


def test_the_resource_path_may_differ_from_the_mount_path_by_a_trailing_slash():
    assert _problems(_mount("a", "/a/mcp", external_auth=_bundle("/a/mcp/"))) == []


def test_a_mount_that_is_not_a_mcp_mount_is_rejected():
    problems = _problems({"name": "a"}, _mount("b", "/b/mcp"))

    assert problems == ["config.ai.mounts[0] must be a McpMount"]


def test_external_auth_must_be_a_bundle():
    problems = _problems(_mount("a", "/a/mcp", external_auth={"issuer": "x"}))

    assert problems == ["mount 'a' external_auth must be a McpExternalAuthConfig"]


# --- resources and metadata routes --------------------------------------------


def test_equal_resources_name_both_mounts():
    shared = "https://api.example.test/shared/mcp"
    problems = _problems(
        _mount("alpha", "/a/mcp", external_auth=_bundle("/a/mcp", resource=shared)),
        _mount("beta", "/b/mcp", external_auth=_bundle("/b/mcp", resource=shared)),
    )

    assert any(
        "mount 'alpha' and mount 'beta' use the same external_auth.resource" in problem
        for problem in problems
    )


def test_a_resource_equal_to_the_default_bundle_is_rejected():
    default = _bundle("/mcp")
    problems = _problems(
        _mount(
            "alpha",
            "/a/mcp",
            external_auth=_bundle("/a/mcp", resource=default.resource),
        ),
        external_auth=default,
    )

    assert any(
        "the default mount (config.ai.mount_path) and mount 'alpha' use the same "
        "external_auth.resource" in problem
        for problem in problems
    )


def test_resources_on_different_hosts_with_one_path_collide_on_the_metadata_route():
    # The default mount is published under another path than it is served at
    # (a reverse proxy rewrites it); resources differ, the metadata route is one.
    default = _bundle("/public/mcp", host="one.example.test")
    problems = _problems(
        _mount(
            "alpha",
            "/public/mcp",
            external_auth=_bundle("/public/mcp", host="two.example.test"),
        ),
        external_auth=default,
        mount_path="/mcp",
    )

    assert any(
        "the default mount (config.ai.mount_path) and mount 'alpha' would publish "
        "their protected resource metadata at the same route "
        "'/.well-known/oauth-protected-resource/public/mcp'" in problem
        for problem in problems
    )
    assert not any("same external_auth.resource" in problem for problem in problems)


def test_a_mount_without_a_bundle_cannot_collide_on_resources():
    problems = _problems(
        _mount("alpha", "/a/mcp", external_auth=None),
        _mount("beta", "/b/mcp", external_auth=None),
    )

    assert problems == []


@pytest.mark.parametrize(
    "resource",
    [None, 5, "", ["https://api.example.test/a/mcp"], "https://[::1/a/mcp"],
    ids=["none", "number", "empty", "list", "unsplittable"],
)
def test_a_resource_that_cannot_be_read_is_reported_instead_of_raising(resource):
    problems = _problems(
        _mount("alpha", "/a/mcp", external_auth=_bundle("/a/mcp", resource=resource)),
        _mount("beta", "/b/mcp"),
    )

    assert problems == [
        "mount 'alpha' external_auth: resource must be an absolute https URL "
        "without a query or fragment"
    ]


# --- reporting ----------------------------------------------------------------


def test_every_problem_is_reported_at_once():
    cfg = _cfg(
        _mount("alpha", "/x/mcp", app_factory="broken"),
        _mount("beta", "/x/mcp"),
        _mount("gamma", "/g/mcp", external_auth=None, accept_admin_tokens=False),
    )

    with pytest.raises(RuntimeError) as exc_info:
        validate_mounts(cfg)

    message = str(exc_info.value)
    assert message.startswith("Invalid config.ai.mounts: ")
    assert message.endswith(".")
    assert "mount 'alpha' app_factory 'broken'" in message
    assert "mount 'alpha' and mount 'beta' use the same path '/x/mcp'" in message
    assert "mount 'gamma' accept_admin_tokens=False requires external_auth" in message


def test_validate_mounts_accepts_a_valid_configuration():
    validate_mounts(_cfg(_mount("a", "/a/mcp")))


def test_production_rejects_an_http_loopback_resource_only_there():
    http_bundle = _bundle("/a/mcp", resource="http://127.0.0.1/a/mcp")
    mount = _mount("a", "/a/mcp", external_auth=http_bundle)

    assert mount_problems(_cfg(mount)) == []

    cfg = _cfg(mount)
    cfg.exec_env = "production"
    assert mount_problems(cfg) == [
        "mount 'a' external_auth: resource may use http for a loopback host only "
        "outside production"
    ]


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
