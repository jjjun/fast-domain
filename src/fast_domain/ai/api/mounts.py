"""MCP mounts: validation, factory loading, registration and start.

``config.ai.mounts`` lists ``McpMount`` entries next to the default mount at
``config.ai.mount_path``. Each one is served behind its own ``AuthGuardASGIApp``
with its own ``McpExternalAuthConfig``; the ASGI app behind the guard is built by
the mount's ``app_factory``. ``setup_ai_feature`` validates and registers the
mounts, and ``ai_lifespan`` runs the factories and enters their lifespans.

The default mount shares the registration (``register_mount``) and the start
(``start_mount``) with the extra mounts. Only its factory
(``server.create_default_mount``) and the arguments of its guard differ.
"""

from __future__ import annotations

import inspect
from contextlib import AsyncExitStack
from importlib import import_module
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from fast_domain import get_fast_domain_logger
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.api.protected_resource import (
    metadata_path,
    register_metadata_route,
)
from fast_domain.ai.config import (
    McpExternalAuthConfig,
    McpMount,
    external_auth_problems,
)
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME
from fast_domain.ai.server import send_unavailable

logger = get_fast_domain_logger(__name__)

DEFAULT_MOUNT_LABEL = "the default mount (config.ai.mount_path)"


class MountSlot:
    """The ASGI app behind the guard of one mount, the default mount included.

    ``setup_ai_feature`` registers the guard and ``ai_lifespan`` runs the factory
    after it. ``app`` is set while the mount's lifespan runs. A registered mount
    whose lifespan is not running (after shutdown, or before a second start)
    answers ``503``. Before ``setup_ai_feature`` has run the mount has no route
    at all. The slot lives on ``app.state``, so two applications in one process
    do not share it.
    """

    def __init__(self) -> None:
        self.app: Any = None

    async def __call__(self, scope, receive, send) -> None:
        app = self.app
        if app is None:
            await send_unavailable(send)
            return
        await app(scope, receive, send)


def _mount_label(mount: McpMount, index: int, *, name_is_unique: bool) -> str:
    """How a message names a mount; the index tells apart mounts with one name."""
    if not isinstance(mount.name, str) or not mount.name:
        return f"config.ai.mounts[{index}]"
    if name_is_unique:
        return f"mount {mount.name!r}"
    return f"mount {mount.name!r} (config.ai.mounts[{index}])"


def is_valid_mount_path(path: Any) -> bool:
    return (
        isinstance(path, str)
        and path.startswith("/")
        and bool(path.rstrip("/"))
        and not any(char.isspace() or char in "?#{}" for char in path)
    )


def _resource_path(external_auth: McpExternalAuthConfig) -> str | None:
    """Path component of ``resource``, or ``None`` when it cannot be read."""
    resource = external_auth.resource
    if not isinstance(resource, str) or not resource:
        return None
    try:
        return urlsplit(resource).path
    except ValueError:
        return None


def _is_valid_params(params: Any) -> bool:
    return isinstance(params, dict) and all(
        isinstance(key, str) and isinstance(value, str) for key, value in params.items()
    )


def _split_factory(app_factory: Any) -> tuple[str, str] | None:
    """Split ``"package.module:function"``; ``None`` for any other value."""
    if not isinstance(app_factory, str):
        return None
    module_path, separator, function_name = app_factory.partition(":")
    if not separator or not module_path or not function_name:
        return None
    return module_path, function_name


def _mount_own_problems(mount: McpMount, label: str, *, cfg: Any) -> list[str]:
    """Problems of one mount that do not involve another mount."""
    problems: list[str] = []
    if not isinstance(mount.name, str) or not mount.name:
        problems.append(f"{label} name must be a non-empty string")
    elif mount.name == DEFAULT_MOUNT_NAME:
        problems.append(
            f"{label} name {DEFAULT_MOUNT_NAME!r} is reserved for the default mount"
        )

    if not is_valid_mount_path(mount.path):
        problems.append(
            f"{label} path {mount.path!r} must start with '/', must not be '/' "
            "and must not contain whitespace, '?', '#', '{' or '}'"
        )

    if _split_factory(mount.app_factory) is None:
        problems.append(
            f"{label} app_factory {mount.app_factory!r} must be "
            "'package.module:function'"
        )

    if not _is_valid_params(mount.params):
        problems.append(f"{label} params must be a dict of str to str")
    if not isinstance(mount.accept_admin_tokens, bool):
        problems.append(f"{label} accept_admin_tokens must be a bool")

    external_auth = mount.external_auth
    if external_auth is None:
        if mount.accept_admin_tokens is False:
            problems.append(f"{label} accept_admin_tokens=False requires external_auth")
    elif not isinstance(external_auth, McpExternalAuthConfig):
        problems.append(f"{label} external_auth must be a McpExternalAuthConfig")
    else:
        problems += [
            f"{label} external_auth: {problem}"
            for problem in external_auth_problems(cfg, external_auth)
        ]
        resource_path = _resource_path(external_auth)
        if (
            resource_path is not None
            and resource_path.rstrip("/")
            and is_valid_mount_path(mount.path)
            and resource_path.rstrip("/") != mount.path.rstrip("/")
        ):
            problems.append(
                f"{label} external_auth.resource path {resource_path!r} must "
                f"equal the mount path {mount.path!r}"
            )
    return problems


def _paths_overlap(first: str, second: str) -> bool:
    """Whether the paths are equal or one is a path-segment prefix of the other."""
    return (
        first == second
        or first.startswith(second + "/")
        or second.startswith(first + "/")
    )


def _cross_mount_problems(
    cfg: Any, labelled_mounts: list[tuple[str, McpMount]]
) -> list[str]:
    """Problems that involve two mounts; every message names both."""
    problems: list[str] = []

    for position, (first_label, first) in enumerate(labelled_mounts):
        for second_label, second in labelled_mounts[position + 1 :]:
            if isinstance(first.name, str) and first.name and first.name == second.name:
                problems.append(
                    f"{first_label} and {second_label} have the same name "
                    f"{first.name!r}"
                )

    paths: list[tuple[str, str]] = [
        (DEFAULT_MOUNT_LABEL, cfg.ai.mount_path.rstrip("/"))
    ]
    paths += [
        (label, mount.path.rstrip("/"))
        for label, mount in labelled_mounts
        if is_valid_mount_path(mount.path)
    ]
    for position, (first_label, first_path) in enumerate(paths):
        for second_label, second_path in paths[position + 1 :]:
            if first_path == second_path:
                problems.append(
                    f"{first_label} and {second_label} use the same path {first_path!r}"
                )
            elif _paths_overlap(first_path, second_path):
                problems.append(
                    f"{first_label} path {first_path!r} and {second_label} path "
                    f"{second_path!r} overlap: one is a path-segment prefix of "
                    "the other"
                )

    bundles: list[tuple[str, McpExternalAuthConfig]] = []
    if isinstance(cfg.ai.external_auth, McpExternalAuthConfig):
        bundles.append((DEFAULT_MOUNT_LABEL, cfg.ai.external_auth))
    bundles += [
        (label, mount.external_auth)
        for label, mount in labelled_mounts
        if isinstance(mount.external_auth, McpExternalAuthConfig)
    ]
    bundles = [
        (label, bundle)
        for label, bundle in bundles
        if _resource_path(bundle) is not None
    ]
    for position, (first_label, first) in enumerate(bundles):
        for second_label, second in bundles[position + 1 :]:
            if first.resource == second.resource:
                problems.append(
                    f"{first_label} and {second_label} use the same "
                    f"external_auth.resource {first.resource!r}"
                )
            elif metadata_path(first) == metadata_path(second):
                problems.append(
                    f"{first_label} and {second_label} would publish their "
                    f"protected resource metadata at the same route "
                    f"{metadata_path(first)!r}"
                )
    return problems


def mount_problems(cfg: Any) -> list[str]:
    """Return every problem of ``cfg.ai.mounts`` (an empty list when valid).

    Checks each mount on its own, then the mounts against each other and
    against the default mount: unique names, no overlapping paths, pairwise
    different ``resource`` values and metadata routes.
    """
    mounts = cfg.ai.mounts
    if not mounts:
        return []
    problems: list[str] = []
    labelled_mounts: list[tuple[str, McpMount]] = []
    names = [mount.name for mount in mounts if isinstance(mount, McpMount)]
    for index, mount in enumerate(mounts):
        if not isinstance(mount, McpMount):
            problems.append(f"config.ai.mounts[{index}] must be a McpMount")
            continue
        label = _mount_label(mount, index, name_is_unique=names.count(mount.name) == 1)
        labelled_mounts.append((label, mount))
        problems += _mount_own_problems(mount, label, cfg=cfg)
    problems += _cross_mount_problems(cfg, labelled_mounts)
    return problems


def validate_mounts(cfg: Any) -> None:
    """Fail startup when ``config.ai.mounts`` is misconfigured (every environment)."""
    problems = mount_problems(cfg)
    if problems:
        raise RuntimeError("Invalid config.ai.mounts: " + "; ".join(problems) + ".")


def _mount_entries(app: Any) -> dict[str, MountSlot]:
    """The slots of ``app`` by mount name; the default mount is ``"default"``."""
    try:
        return app.state.ai_mounts
    except AttributeError:
        entries: dict[str, MountSlot] = {}
        app.state.ai_mounts = entries
        return entries


def register_guard(app: Any, path: str, guard: Any) -> None:
    """Serve ``guard`` at ``<path>/...`` (mount) and at exactly ``<path>`` (route)."""
    exact_path = path.rstrip("/")
    app.mount(exact_path, guard)
    if exact_path:
        app.add_route(exact_path, guard, include_in_schema=False)


def is_mount_registered(app: Any, name: str) -> bool:
    """Whether the mount called ``name`` is already registered on ``app``."""
    return name in _mount_entries(app)


def register_mount(
    app: Any,
    name: str,
    path: str,
    external_auth: McpExternalAuthConfig | None,
    *,
    mount_name: str | None,
    accept_admin_tokens: bool = True,
) -> MountSlot:
    """Register a guard in front of a new slot at ``path`` and store the slot.

    ``name`` is the key of the slot (``"default"`` for the default mount).
    ``mount_name`` is the name the guard puts in its log lines and in the
    principal; it is ``None`` for the default mount. The caller checks
    ``is_mount_registered`` first.
    """
    slot = MountSlot()
    guard = AuthGuardASGIApp(
        slot,
        external_auth,
        mount_name=mount_name,
        accept_admin_tokens=accept_admin_tokens,
    )
    register_guard(app, path, guard)
    _mount_entries(app)[name] = slot
    return slot


def mount_extra_app(app: Any, mount: McpMount) -> MountSlot:
    """Register the guarded mount of ``mount`` on ``app`` (idempotent per name).

    Like the default mount, the guard is registered as a Starlette mount
    (``<path>/...``) and as a route for the exact path, so a request for
    ``<path>`` is answered by the guard instead of a redirect. The protected
    resource metadata route is added when the mount has ``external_auth``.
    """
    entry = _mount_entries(app).get(mount.name)
    if entry is not None:
        return entry
    entry = register_mount(
        app,
        mount.name,
        mount.path,
        mount.external_auth,
        mount_name=mount.name,
        accept_admin_tokens=mount.accept_admin_tokens,
    )
    if mount.external_auth is not None:
        register_metadata_route(app, mount.external_auth)
    logger.info("Mounted MCP server %r at %s", mount.name, mount.path.rstrip("/"))
    return entry


def _resolve_factory(mount: McpMount) -> Any:
    spec = _split_factory(mount.app_factory)
    if spec is None:
        raise RuntimeError(
            f"MCP mount {mount.name!r}: app_factory {mount.app_factory!r} must be "
            "'package.module:function'"
        )
    module_path, function_name = spec
    try:
        module = import_module(module_path)
    except Exception as exc:
        raise RuntimeError(
            f"MCP mount {mount.name!r}: cannot import the module of app_factory "
            f"{mount.app_factory!r}: {exc}"
        ) from exc
    factory = getattr(module, function_name, None)
    if not callable(factory):
        raise RuntimeError(
            f"MCP mount {mount.name!r}: app_factory {mount.app_factory!r} is not "
            "a callable"
        )
    return factory


def build_mount_app(mount: McpMount) -> tuple[Any, Any]:
    """Call the factory of ``mount`` and return its ``(asgi_app, lifespan)``.

    Raises ``RuntimeError`` naming the mount when the factory cannot be
    imported, raises, or returns anything but a pair of an ASGI callable and an
    async context manager.
    """
    factory = _resolve_factory(mount)
    try:
        result = factory(mount)
    except Exception as exc:
        raise RuntimeError(
            f"MCP mount {mount.name!r}: app_factory {mount.app_factory!r} raised "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise RuntimeError(
            f"MCP mount {mount.name!r}: app_factory {mount.app_factory!r} must be "
            "a plain function, not a coroutine function"
        )
    if (
        not isinstance(result, (tuple, list))
        or len(result) != 2
        or not callable(result[0])
        or not hasattr(result[1], "__aenter__")
        or not hasattr(result[1], "__aexit__")
    ):
        raise RuntimeError(
            f"MCP mount {mount.name!r}: app_factory {mount.app_factory!r} must "
            "return (asgi_app, lifespan): an ASGI callable and an async context "
            "manager"
        )
    return result[0], result[1]


def _stop(entry: MountSlot) -> None:
    entry.app = None


class BuiltMount(NamedTuple):
    """What the factory of ``mount`` returned."""

    mount: McpMount
    app: Any
    lifespan: Any


def build_extra_mounts(cfg: Any) -> list[BuiltMount]:
    """Run the factory of every mount in ``cfg.ai.mounts``, in order.

    Nothing is started here, so a factory that fails leaves no lifespan
    running and the error reaches the caller as the ``RuntimeError`` of
    ``build_mount_app``.
    """
    return [BuiltMount(mount, *build_mount_app(mount)) for mount in cfg.ai.mounts]


async def start_mount(
    app: Any, name: str, asgi_app: Any, lifespan: Any, stack: AsyncExitStack
) -> None:
    """Enter ``lifespan`` on ``stack`` and make the mount called ``name`` serve.

    The mount is registered by now (``setup_ai_feature``): it answers ``503``
    until its lifespan has started here and again once it is left. The mount
    stops serving before its lifespan is left, which happens in reverse order
    when ``stack`` closes.
    """
    entry = _mount_entries(app)[name]
    await stack.enter_async_context(lifespan)
    stack.callback(_stop, entry)
    entry.app = asgi_app


async def start_extra_mounts(
    app: Any, built: list[BuiltMount], stack: AsyncExitStack
) -> None:
    """Start each built extra mount on ``stack``, in order."""
    for mount, asgi_app, lifespan in built:
        try:
            await start_mount(app, mount.name, asgi_app, lifespan, stack)
        except Exception:
            logger.exception("The lifespan of MCP mount %r failed to start", mount.name)
            raise
        logger.info("Started MCP mount %r", mount.name)
