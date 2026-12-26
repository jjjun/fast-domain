"""Table tests for auth rules that more than one public entry point applies.

Each table lists inputs and the result that every entry point must give for
them:

- audience normalisation: ``normalize_token_audience`` (the JWT strategy) and
  the ``audience`` diagnostic of ``run_auth_doctor``
- longest-prefix mount lookup: ``resolve_mount_for_path`` (from ``AuthConfig``)
  and ``find_auth_mount_for_path`` (from the backend mount registry)
- ``Authorization: Bearer`` reading: ``extract_stream_auth_tokens`` here, and
  the MCP guard in ``tests/unit_tests/ai/test_guard_bearer_header.py``; both
  use the header table of ``tests/support/bearer_headers.py``
- role gate: ``require_any_role`` and ``require_tenant_role``

The tests call public entry points only, so they do not depend on where the
shared code lives.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.params import Depends as DependsParam
from fastapi.testclient import TestClient

from fast_domain.auth import backend
from fast_domain.auth.backend import AuthMount
from fast_domain.auth.config import AuthConfig, TenantMount
from fast_domain.auth.dependencies import (
    get_current_active_user,
    require_any_role,
    require_tenant,
    require_tenant_role,
)
from fast_domain.auth.jwt import FastDomainJWTStrategy, normalize_token_audience
from fast_domain.auth.models import UserRole
from fast_domain.auth.mounts import resolve_mount_for_path
from fast_domain.auth.ops import run_auth_doctor
from fast_domain.auth.streaming import extract_stream_auth_tokens
from tests.support.bearer_headers import BEARER_HEADER_CASES, bearer_scope

TEST_SECRET = "shared-rules-test-secret-with-at-least-32-bytes"

# --- audience normalisation ---------------------------------------------------


class _StrSubclass(str):
    pass


# (configured audience, normalised list, values that are not in the list)
AUDIENCE_CASES = [
    pytest.param("mine-dashboard", ["mine-dashboard"], ["mine"], id="string"),
    pytest.param("", [""], [" "], id="empty-string"),
    pytest.param(" spaced ", [" spaced "], ["spaced"], id="whitespace-kept"),
    pytest.param("a,b", ["a,b"], ["a", "b"], id="comma-not-split"),
    pytest.param("ab", ["ab"], ["a", "b"], id="string-not-iterated"),
    pytest.param(_StrSubclass("sub"), ["sub"], ["su"], id="str-subclass"),
    pytest.param(["a", "b"], ["a", "b"], ["a,b", "ab"], id="list"),
    pytest.param(
        ["b", "a", "b"], ["b", "a", "b"], ["c"], id="order-and-duplicates-kept"
    ),
    pytest.param([], [], ["", "a"], id="empty-list"),
    pytest.param(("a", "b"), ["a", "b"], ["c"], id="tuple"),
    pytest.param({"a"}, ["a"], ["b"], id="set"),
    pytest.param(frozenset({"a"}), ["a"], ["b"], id="frozenset"),
    pytest.param([" a ", ""], [" a ", ""], ["a"], id="members-not-stripped"),
    pytest.param(["a", 1, None], ["a", 1, None], ["1"], id="non-string-members"),
    pytest.param({"a": 1}, ["a"], [1], id="dict-keys"),
    pytest.param(b"ab", [97, 98], ["ab", "a"], id="bytes-give-integers"),
]

AUDIENCE_TYPE_ERROR_VALUES = [
    pytest.param(None, id="none"),
    pytest.param(5, id="int"),
    pytest.param(1.5, id="float"),
]


def _doctor_config(audience) -> SimpleNamespace:
    auth = AuthConfig(enable=True)
    auth.access_token_audience = audience
    return SimpleNamespace(
        auth=auth, exec_env="dev", data_path="C:/tmp/fast-domain-data"
    )


def _doctor_audience_diagnostic(audience, expected_audience):
    diagnostics = run_auth_doctor(
        _doctor_config(audience), expected_audience=expected_audience
    )
    (diagnostic,) = [item for item in diagnostics if item.name == "audience"]
    return diagnostic


@pytest.mark.parametrize(("audience", "expected", "absent"), AUDIENCE_CASES)
def test_normalize_token_audience_returns_a_new_list(audience, expected, absent):
    result = normalize_token_audience(audience)

    assert result == expected
    assert type(result) is list
    assert result is not audience
    if isinstance(audience, str):
        assert result[0] is audience


@pytest.mark.parametrize(
    ("audience", "expected"),
    [
        pytest.param("mine-dashboard", ["mine-dashboard"], id="string"),
        pytest.param(["a", "b"], ["a", "b"], id="list"),
    ],
)
def test_jwt_strategy_validates_the_normalised_audience(audience, expected):
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=60,
        token_audience=audience,
        algorithm="HS256",
    )

    assert strategy.token_audience == expected


@pytest.mark.parametrize(("audience", "expected", "absent"), AUDIENCE_CASES)
def test_auth_doctor_compares_with_the_normalised_audience(
    audience, expected, absent
):
    for member in expected:
        if member is None:
            # expected_audience=None means "no expected audience" to the doctor.
            continue
        diagnostic = _doctor_audience_diagnostic(audience, member)
        assert diagnostic.level == "ok"
        assert diagnostic.message == f"audience includes {member}"

    for value in absent:
        diagnostic = _doctor_audience_diagnostic(audience, value)
        assert diagnostic.level == "fail"
        assert diagnostic.message == (
            f"audience mismatch: expected {value}, configured {audience}"
        )


@pytest.mark.parametrize("audience", AUDIENCE_TYPE_ERROR_VALUES)
def test_audience_that_is_not_iterable_raises_type_error(audience):
    with pytest.raises(TypeError):
        normalize_token_audience(audience)

    with pytest.raises(TypeError):
        run_auth_doctor(_doctor_config(audience), expected_audience="expected")


def test_audience_iterator_is_consumed_into_a_list():
    assert normalize_token_audience(iter(["a", "b"])) == ["a", "b"]

    diagnostic = _doctor_audience_diagnostic(iter(["a", "b"]), "b")
    assert diagnostic.level == "ok"


# --- longest-prefix mount lookup ----------------------------------------------

# Each mount set lists (tenant, base_path); the first entry is the default mount.
_TWO_MOUNTS = [("default", "/auth"), ("a", "/a/auth")]
_NESTED = [("default", "/api"), ("a", "/api/v2"), ("b", "/api/v2/admin")]
_NESTED_LONGEST_FIRST = [("default", "/api/v2/admin"), ("a", "/api/v2"), ("b", "/api")]
_TRAILING_SLASH = [("default", "/auth/"), ("a", "/a/auth")]
_EMPTY_BASE_PATH = [("default", ""), ("a", "/a/auth")]
_ROOT_BASE_PATH = [("default", "/"), ("a", "/a/auth")]
_SAME_BASE_PATH = [("default", "/auth"), ("a", "/auth"), ("b", "/auth")]
_SAME_TENANT_BASE_PATH = [("default", "/auth"), ("a", "/x"), ("b", "/x")]

# (mount set, request path, tenant of the mount that serves it or None)
MOUNT_PATH_CASES = [
    pytest.param(_TWO_MOUNTS, "/auth", "default", id="exact-base-path"),
    pytest.param(_TWO_MOUNTS, "/auth/login", "default", id="below-base-path"),
    pytest.param(_TWO_MOUNTS, "/auth/", "default", id="trailing-slash-on-path"),
    pytest.param(_TWO_MOUNTS, "/auth//login", "default", id="double-slash"),
    pytest.param(_TWO_MOUNTS, "/a/auth", "a", id="tenant-exact"),
    pytest.param(_TWO_MOUNTS, "/a/auth/login", "a", id="tenant-below"),
    pytest.param(_TWO_MOUNTS, "/authx", None, id="string-prefix-not-a-segment"),
    pytest.param(_TWO_MOUNTS, "/authx/login", None, id="string-prefix-with-tail"),
    pytest.param(_TWO_MOUNTS, "/auth-extra", None, id="string-prefix-with-dash"),
    pytest.param(_TWO_MOUNTS, "/auth?next=/", None, id="query-is-not-a-separator"),
    pytest.param(_TWO_MOUNTS, "/a", None, id="shorter-than-base-path"),
    pytest.param(_TWO_MOUNTS, "/a/authx", None, id="tenant-string-prefix"),
    pytest.param(_TWO_MOUNTS, "/x/auth/login", None, id="base-path-in-the-middle"),
    pytest.param(_TWO_MOUNTS, "/AUTH/login", None, id="case-sensitive"),
    pytest.param(_TWO_MOUNTS, "auth/login", None, id="no-leading-slash"),
    pytest.param(_TWO_MOUNTS, "", None, id="empty-path"),
    pytest.param(_TWO_MOUNTS, "/", None, id="root-path"),
    pytest.param(_TWO_MOUNTS, "/unrelated/path", None, id="no-match"),
    pytest.param(_NESTED, "/api/users", "default", id="nested-shortest"),
    pytest.param(_NESTED, "/api/v2/users", "a", id="nested-middle"),
    pytest.param(_NESTED, "/api/v2/admin/users", "b", id="nested-longest"),
    pytest.param(_NESTED, "/api/v2/admin", "b", id="nested-longest-exact"),
    pytest.param(_NESTED, "/api/v2x", "default", id="nested-falls-back-to-parent"),
    pytest.param(_NESTED, "/api/v2/adminx", "a", id="nested-falls-back-one-level"),
    pytest.param(_NESTED, "/apix/v2", None, id="nested-no-match"),
    pytest.param(
        _NESTED_LONGEST_FIRST, "/api/users", "b", id="longest-first-shortest"
    ),
    pytest.param(
        _NESTED_LONGEST_FIRST, "/api/v2/users", "a", id="longest-first-middle"
    ),
    pytest.param(
        _NESTED_LONGEST_FIRST,
        "/api/v2/admin/users",
        "default",
        id="longest-first-longest",
    ),
    pytest.param(_TRAILING_SLASH, "/auth/", "default", id="base-slash-exact"),
    pytest.param(_TRAILING_SLASH, "/auth", None, id="base-slash-without-slash"),
    pytest.param(_TRAILING_SLASH, "/auth/login", None, id="base-slash-below"),
    pytest.param(
        _TRAILING_SLASH, "/auth//login", "default", id="base-slash-double-slash"
    ),
    pytest.param(_EMPTY_BASE_PATH, "", "default", id="empty-base-empty-path"),
    pytest.param(_EMPTY_BASE_PATH, "/", "default", id="empty-base-root-path"),
    pytest.param(_EMPTY_BASE_PATH, "/anything", "default", id="empty-base-any-path"),
    pytest.param(_EMPTY_BASE_PATH, "/a/auth/login", "a", id="empty-base-longer-wins"),
    pytest.param(_EMPTY_BASE_PATH, "relative", None, id="empty-base-relative-path"),
    pytest.param(_ROOT_BASE_PATH, "/", "default", id="root-base-exact"),
    pytest.param(_ROOT_BASE_PATH, "/x", None, id="root-base-below"),
    pytest.param(_ROOT_BASE_PATH, "//x", "default", id="root-base-double-slash"),
    pytest.param(_ROOT_BASE_PATH, "/a/auth/x", "a", id="root-base-tenant"),
    pytest.param(_SAME_BASE_PATH, "/auth/login", "default", id="equal-length-first"),
    pytest.param(_SAME_TENANT_BASE_PATH, "/x/login", "a", id="equal-length-tenants"),
]

MOUNT_PATH_ERROR_CASES = [
    pytest.param(None, AttributeError, id="none"),
    pytest.param(b"/auth/login", TypeError, id="bytes"),
]


def _auth_config(mounts: list[tuple[str, str]]) -> AuthConfig:
    (default_tenant, default_base_path), *tenant_mounts = mounts
    return AuthConfig(
        tenant=default_tenant,
        base_path=default_base_path,
        tenant_mounts=[
            TenantMount(tenant=tenant, base_path=base_path)
            for tenant, base_path in tenant_mounts
        ],
    )


def _mount_registry(auth: AuthConfig) -> dict[str, AuthMount]:
    """Build the registry ``configure_auth()`` would build, without validation."""
    return {
        settings.tenant: AuthMount(
            settings=settings,
            get_user_manager=None,
            current_user=None,
            current_active_user=None,
            current_user_optional=None,
        )
        for settings in auth.resolve_all_mounts()
    }


@pytest.mark.parametrize(("mounts", "path", "expected_tenant"), MOUNT_PATH_CASES)
def test_mount_lookups_pick_the_longest_segment_prefix(
    monkeypatch, mounts, path, expected_tenant
):
    auth = _auth_config(mounts)
    registry = _mount_registry(auth)
    monkeypatch.setattr(backend, "_mount_registry", registry)

    from_config = resolve_mount_for_path(auth, path)
    from_config_method = auth.resolve_mount_for_path(path)
    from_registry = backend.find_auth_mount_for_path(path)

    if expected_tenant is None:
        assert from_config is None
        assert from_config_method is None
        assert from_registry is None
    else:
        assert from_registry is registry[expected_tenant]
        assert from_config == registry[expected_tenant].settings
        assert from_config_method == from_config
        assert from_config.tenant == expected_tenant


@pytest.mark.parametrize(("path", "error"), MOUNT_PATH_ERROR_CASES)
def test_mount_lookups_raise_for_a_path_that_is_not_a_string(
    monkeypatch, path, error
):
    auth = _auth_config(_TWO_MOUNTS)
    monkeypatch.setattr(backend, "_mount_registry", _mount_registry(auth))

    with pytest.raises(error):
        resolve_mount_for_path(auth, path)
    with pytest.raises(error):
        backend.find_auth_mount_for_path(path)


def test_registry_lookup_reads_the_registry_and_not_the_config(monkeypatch):
    registry = _mount_registry(_auth_config(_TWO_MOUNTS))
    monkeypatch.setattr(backend, "_mount_registry", registry)

    def _fail(*_args, **_kwargs):
        raise AssertionError("find_auth_mount_for_path must read the registry")

    monkeypatch.setattr(AuthConfig, "resolve_mount_for_path", _fail)
    monkeypatch.setattr(AuthConfig, "resolve_all_mounts", _fail)

    assert backend.find_auth_mount_for_path("/a/auth/me") is registry["a"]


# --- Authorization: Bearer reading --------------------------------------------


@pytest.fixture
def bearer_only_auth(test_config):
    test_config.auth.enable_bearer = True
    test_config.auth.enable_cookie = False
    return test_config.auth


@pytest.mark.parametrize(("header_values", "expected"), BEARER_HEADER_CASES)
def test_stream_auth_tokens_read_the_bearer_header(
    bearer_only_auth, header_values, expected
):
    request = Request(bearer_scope(header_values))

    tokens = extract_stream_auth_tokens(
        request, bearer_only_auth.resolve_default_mount()
    )

    assert tokens == (() if expected is None else (expected,))


def test_stream_auth_tokens_ignore_the_header_when_bearer_is_disabled(test_config):
    test_config.auth.enable_bearer = False
    test_config.auth.enable_cookie = False
    request = Request(bearer_scope([b"Bearer abc"]))

    tokens = extract_stream_auth_tokens(
        request, test_config.auth.resolve_default_mount()
    )

    assert tokens == ()


@pytest.mark.parametrize(
    ("enable_bearer", "header_values", "cookie", "expected"),
    [
        pytest.param(True, [b"Bearer abc"], b"def", ("abc", "def"), id="both"),
        pytest.param(True, [b"Bearer abc"], b"abc", ("abc",), id="same-token-once"),
        pytest.param(True, [b"Basic abc"], b"def", ("def",), id="cookie-only"),
        pytest.param(True, [b"Bearer abc"], None, ("abc",), id="bearer-only"),
        pytest.param(False, [b"Bearer abc"], b"def", ("def",), id="bearer-disabled"),
        pytest.param(True, [], None, (), id="neither"),
    ],
)
def test_stream_auth_tokens_put_the_bearer_token_before_the_cookie(
    test_config, enable_bearer, header_values, cookie, expected
):
    test_config.auth.enable_bearer = enable_bearer
    test_config.auth.enable_cookie = True
    mount = test_config.auth.resolve_default_mount()
    extra_headers = []
    if cookie is not None:
        cookie_header = mount.cookie_name.encode() + b"=" + cookie
        extra_headers.append((b"cookie", cookie_header))
    request = Request(bearer_scope(header_values, extra_headers))

    assert extract_stream_auth_tokens(request, mount) == expected


# --- role gate ----------------------------------------------------------------

GATE_TENANT = "a"
OUTSIDER_ROLE = "outsider"
LONG_ROLE = "x" * 60


def _any_role_gate(roles, **kwargs):
    return require_any_role(*roles, **kwargs)


def _tenant_role_gate(roles, **kwargs):
    return require_tenant_role(GATE_TENANT, *roles, **kwargs)


GATE_FACTORIES = [
    pytest.param(_any_role_gate, id="require_any_role"),
    pytest.param(_tenant_role_gate, id="require_tenant_role"),
]

# (roles, include_admin, allowlist in the order of the 403 detail)
GATE_ALLOWLIST_CASES = [
    pytest.param(("visitor",), True, ["visitor", "admin"], id="admin-added"),
    pytest.param(("visitor",), False, ["visitor"], id="admin-not-added"),
    pytest.param((), True, ["admin"], id="admin-only"),
    pytest.param(("admin",), True, ["admin"], id="admin-listed-once"),
    pytest.param(("admin",), False, ["admin"], id="explicit-admin"),
    pytest.param((UserRole.ADMIN,), True, ["admin"], id="enum-admin"),
    pytest.param((UserRole.ADMIN,), False, ["admin"], id="enum-admin-strict"),
    pytest.param((UserRole.USER, "user"), False, ["user"], id="enum-and-string"),
    pytest.param(
        ("admin", "visitor"), True, ["admin", "visitor"], id="admin-keeps-its-place"
    ),
    pytest.param(
        ("b", "a", "b"), True, ["b", "a", "admin"], id="order-kept-duplicates-dropped"
    ),
    pytest.param(
        ("visitor", " visitor ", "visitor\n"),
        False,
        ["visitor"],
        id="whitespace-stripped",
    ),
    pytest.param(("Admin",), True, ["Admin", "admin"], id="case-sensitive"),
    pytest.param(("ADMIN",), False, ["ADMIN"], id="upper-case-is-another-role"),
    pytest.param((LONG_ROLE,), False, ["x" * 50], id="truncated-to-50"),
    pytest.param(
        ("x" * 50 + "a", "x" * 50 + "b"),
        False,
        ["x" * 50],
        id="truncated-then-deduplicated",
    ),
    pytest.param(("a, b",), False, ["a, b"], id="comma-in-a-role"),
    pytest.param(("visitor",), 1, ["visitor", "admin"], id="truthy-include-admin"),
    pytest.param(("visitor",), None, ["visitor"], id="falsy-include-admin"),
]

# (roles, include_admin, error type, message or None)
GATE_CONSTRUCTION_ERROR_CASES = [
    pytest.param(
        (), False, ValueError, "At least one role is required", id="empty-allowlist"
    ),
    pytest.param(("",), True, ValueError, "role must not be blank", id="empty-role"),
    pytest.param(("  ",), False, ValueError, "role must not be blank", id="blank-role"),
    pytest.param(
        ("visitor", ""), True, ValueError, "role must not be blank", id="second-blank"
    ),
    pytest.param(
        ("visi\u200btor",),
        True,
        ValueError,
        "role must not contain control or zero-width characters",
        id="zero-width",
    ),
    pytest.param(
        ("visitor\x00",),
        False,
        ValueError,
        "role must not contain control or zero-width characters",
        id="control-character",
    ),
    pytest.param((None,), True, AttributeError, None, id="none-role"),
    pytest.param((5,), True, AttributeError, None, id="int-role"),
    pytest.param((["visitor"],), True, AttributeError, None, id="list-role"),
]

_PASS = "pass"

# (roles, include_admin, role of the user, outcome). The outcome is _PASS, the
# allowlist that the 403 detail names when the user is refused, or an error type.
GATE_REQUEST_CASES = [
    pytest.param(("visitor",), False, "visitor", _PASS, id="listed"),
    pytest.param(("visitor",), False, " visitor ", _PASS, id="user-role-stripped"),
    pytest.param(("visitor",), False, "\tvisitor\n", _PASS, id="user-role-tab"),
    pytest.param(("visitor",), False, "Visitor", ["visitor"], id="user-role-case"),
    pytest.param(("visitor",), False, "VISITOR", ["visitor"], id="user-role-upper"),
    pytest.param(("visitor",), False, "visitors", ["visitor"], id="user-role-longer"),
    pytest.param(("visitor",), False, "user", ["visitor"], id="other-role"),
    pytest.param(("visitor",), False, "admin", ["visitor"], id="admin-strict"),
    pytest.param(
        ("visitor",), False, UserRole.ADMIN, ["visitor"], id="enum-admin-strict"
    ),
    pytest.param(("visitor",), True, "admin", _PASS, id="admin-implicit"),
    pytest.param(("visitor",), True, UserRole.ADMIN, _PASS, id="enum-admin-implicit"),
    pytest.param(("visitor",), True, " admin ", _PASS, id="admin-stripped"),
    pytest.param(
        ("visitor",), True, "Admin", ["visitor", "admin"], id="admin-case"
    ),
    pytest.param(
        ("visitor",), True, "user", ["visitor", "admin"], id="user-below-allowlist"
    ),
    pytest.param((UserRole.USER,), False, "user", _PASS, id="enum-allows-string"),
    pytest.param((UserRole.USER,), False, UserRole.USER, _PASS, id="enum-allows-enum"),
    pytest.param(("user",), False, "admin", ["user"], id="no-role-hierarchy"),
    pytest.param((LONG_ROLE,), False, "x" * 50, _PASS, id="truncated-allowlist"),
    pytest.param((LONG_ROLE,), False, "x" * 70, _PASS, id="truncated-user-role"),
    pytest.param(
        ("x" * 50,), False, "x" * 49, ["x" * 50], id="shorter-user-role"
    ),
    pytest.param(("visitor",), False, "", ValueError, id="empty-user-role"),
    pytest.param(("visitor",), False, "   ", ValueError, id="blank-user-role"),
    pytest.param(("visitor",), False, "visitor\x00", ValueError, id="control-user-role"),
    pytest.param(
        ("visitor",), False, "visi\u200btor", ValueError, id="zero-width-user-role"
    ),
    pytest.param(("visitor",), False, None, AttributeError, id="none-user-role"),
    pytest.param(("visitor",), False, 5, AttributeError, id="int-user-role"),
]


def _gate_user(role, **fields) -> SimpleNamespace:
    return SimpleNamespace(role=role, **fields)


def _denied_detail(allowlist: list[str]) -> str:
    return "Insufficient permissions. Required roles: " + ", ".join(allowlist)


async def _assert_denied(gate, user, allowlist: list[str]) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await gate(user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == _denied_detail(allowlist)
    assert exc_info.value.headers is None


@pytest.mark.parametrize("factory", GATE_FACTORIES)
@pytest.mark.parametrize(("roles", "include_admin", "allowlist"), GATE_ALLOWLIST_CASES)
async def test_role_gates_build_the_same_allowlist(
    factory, roles, include_admin, allowlist
):
    gate = factory(roles, include_admin=include_admin)

    for role in allowlist:
        user = _gate_user(role)
        assert await gate(user) is user
    await _assert_denied(gate, _gate_user(OUTSIDER_ROLE), allowlist)


@pytest.mark.parametrize("factory", GATE_FACTORIES)
@pytest.mark.parametrize(
    ("roles", "include_admin", "error", "message"), GATE_CONSTRUCTION_ERROR_CASES
)
def test_role_gates_reject_the_same_role_arguments(
    factory, roles, include_admin, error, message
):
    with pytest.raises(error) as exc_info:
        factory(roles, include_admin=include_admin)

    if message is not None:
        assert str(exc_info.value) == message


@pytest.mark.parametrize("factory", GATE_FACTORIES)
@pytest.mark.parametrize(
    ("roles", "include_admin", "user_role", "outcome"), GATE_REQUEST_CASES
)
async def test_role_gates_decide_the_same_way(
    factory, roles, include_admin, user_role, outcome
):
    gate = factory(roles, include_admin=include_admin)
    user = _gate_user(user_role)

    if outcome == _PASS:
        assert await gate(user) is user
        assert await gate(user=user) is user
    elif isinstance(outcome, list):
        await _assert_denied(gate, user, outcome)
    else:
        with pytest.raises(outcome):
            await gate(user)


@pytest.mark.parametrize("factory", GATE_FACTORIES)
async def test_role_gates_read_the_role_only(factory):
    gate = factory(("visitor",), include_admin=True)

    superuser = _gate_user("user", is_superuser=True, is_active=True)
    await _assert_denied(gate, superuser, ["visitor", "admin"])

    inactive = _gate_user("visitor", is_superuser=False, is_active=False)
    assert await gate(inactive) is inactive

    other_tenant = _gate_user("visitor", tenant="another-tenant")
    assert await gate(other_tenant) is other_tenant


async def test_role_gates_differ_in_the_default_of_include_admin():
    admin = _gate_user("admin")

    assert await require_any_role("visitor")(admin) is admin
    await _assert_denied(require_tenant_role(GATE_TENANT, "visitor"), admin, ["visitor"])


def test_require_tenant_role_checks_the_roles_before_the_tenant(monkeypatch):
    stable_dependencies: dict = {}
    monkeypatch.setattr(backend, "_stable_tenant_active_user", stable_dependencies)

    with pytest.raises(ValueError, match="At least one role is required"):
        require_tenant_role(" ", include_admin=False)
    with pytest.raises(ValueError, match="role must not be blank"):
        require_tenant_role(" ", " ")
    with pytest.raises(ValueError, match="At least one role is required"):
        require_tenant_role("unused-tenant", include_admin=False)
    assert stable_dependencies == {}

    with pytest.raises(ValueError, match="tenant must not be blank"):
        require_tenant_role(" ", "editor")
    assert stable_dependencies == {}

    require_tenant_role(" other-tenant ", "editor")
    assert list(stable_dependencies) == ["other-tenant"]


def _only_parameter(dependency) -> inspect.Parameter:
    (parameter,) = inspect.signature(dependency).parameters.values()
    return parameter


@pytest.mark.parametrize("factory", GATE_FACTORIES)
def test_role_gates_expose_one_user_parameter(factory):
    gate = factory(("visitor",), include_admin=True)
    parameter = _only_parameter(gate)

    assert gate.__name__ == "_get_user"
    assert gate.__module__ == "fast_domain.auth.dependencies"
    assert inspect.iscoroutinefunction(gate)
    assert inspect.signature(gate).return_annotation == "User"
    assert parameter.name == "user"
    assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert parameter.annotation == "User"
    assert isinstance(parameter.default, DependsParam)
    assert parameter.default.use_cache is True
    assert factory(("visitor",), include_admin=True) is not gate


def test_require_any_role_depends_on_the_default_active_user_dependency():
    dependency = _only_parameter(require_any_role("visitor")).default.dependency

    assert dependency is get_current_active_user
    assert dependency is backend.current_active_user


async def test_require_tenant_role_depends_on_the_tenant_gate():
    tenant_gate = _only_parameter(
        require_tenant_role(GATE_TENANT, "editor")
    ).default.dependency
    tenant_user = _only_parameter(tenant_gate)

    assert tenant_gate.__name__ == "_get_user"
    assert tenant_user.name == "user"
    assert tenant_user.default.dependency is backend.get_current_active_user_for(
        GATE_TENANT
    )

    # The dependency checks the tenant and leaves the role to the role gate.
    member = _gate_user(OUTSIDER_ROLE, tenant=GATE_TENANT)
    assert await tenant_gate(member) is member
    with pytest.raises(HTTPException) as exc_info:
        await tenant_gate(_gate_user("editor", tenant="other-tenant"))
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "TENANT_MISMATCH"


def _add_user_route(app: FastAPI, path: str, dependency) -> None:
    async def endpoint(user=Depends(dependency)):
        return {"role": user.role, "tenant": user.tenant}

    app.get(path)(endpoint)


def _gate_app() -> FastAPI:
    app = FastAPI()
    _add_user_route(app, "/any", require_any_role("visitor"))
    _add_user_route(app, "/active", get_current_active_user)
    _add_user_route(app, "/tenant", require_tenant_role(GATE_TENANT, "editor"))
    _add_user_route(app, "/tenant-member", require_tenant(GATE_TENANT))
    return app


def test_role_gate_routes_document_the_security_of_their_user_dependency(
    test_config,
):
    test_config.auth.secret_key = TEST_SECRET
    test_config.auth.algorithm = "HS256"
    test_config.auth.enable_bearer = True
    test_config.auth.enable_cookie = True
    test_config.auth.tenant_mounts = [
        TenantMount(tenant=GATE_TENANT, base_path="/a/auth")
    ]
    backend.configure_auth()
    paths = _gate_app().openapi()["paths"]

    def documented(path: str):
        operation = paths[path]["get"]
        return operation.get("security"), operation.get("parameters")

    assert documented("/any") == documented("/active")
    assert documented("/tenant") == documented("/tenant-member")
    assert documented("/any") == (
        [{"OAuth2PasswordBearer": []}, {"APIKeyCookie": []}],
        None,
    )
    assert documented("/tenant") == documented("/any")


def test_role_gate_routes_use_overrides_of_the_user_dependencies():
    app = _gate_app()
    current: dict = {}
    app.dependency_overrides[get_current_active_user] = lambda: current["user"]
    app.dependency_overrides[backend.get_current_active_user_for(GATE_TENANT)] = (
        lambda: current["user"]
    )
    client = TestClient(app)

    def get(path: str, role: str, tenant: str):
        current["user"] = SimpleNamespace(role=role, tenant=tenant)
        return client.get(path)

    allowed = get("/any", "visitor", "default")
    assert allowed.status_code == 200
    assert allowed.json() == {"role": "visitor", "tenant": "default"}
    assert get("/any", "admin", "default").status_code == 200

    denied = get("/any", "user", "default")
    assert denied.status_code == 403
    assert denied.json() == {"detail": _denied_detail(["visitor", "admin"])}
    assert "www-authenticate" not in denied.headers

    assert get("/tenant", "editor", GATE_TENANT).status_code == 200

    wrong_role = get("/tenant", "admin", GATE_TENANT)
    assert wrong_role.status_code == 403
    assert wrong_role.json() == {"detail": _denied_detail(["editor"])}
    assert "www-authenticate" not in wrong_role.headers

    wrong_tenant = get("/tenant", "editor", "default")
    assert wrong_tenant.status_code == 403
    assert wrong_tenant.json() == {"detail": "TENANT_MISMATCH"}

    # The tenant is checked before the role: a user of another tenant gets the
    # tenant answer even when the role would be refused as well.
    wrong_tenant_and_role = get("/tenant", "admin", "default")
    assert wrong_tenant_and_role.status_code == 403
    assert wrong_tenant_and_role.json() == {"detail": "TENANT_MISMATCH"}
