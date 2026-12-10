"""MCP mounts: factory loading, registration and start.

``config.ai.mounts`` lists ``McpMount`` entries next to the default mount at
``config.ai.mount_path``. Each one is served behind its own ``AuthGuardASGIApp``
with its own ``McpExternalAuthConfig``; the ASGI app behind the guard is built by
the mount's ``app_factory``. ``setup_ai_feature`` validates (``mount_validation``)
and registers the mounts, and ``ai_lifespan`` runs the factories and enters their
lifespans.

The default mount shares the registration (``register_mount``) and the start
(``start_mount``) with the extra mounts. Only its factory
(``server.create_default_mount``) and the arguments of its guard differ. The
package ``__init__`` calls that factory, so this module does not import
``fast_domain.ai.server``; the ``503`` of a mount that is not running is sent
with ``responses.send_json``.
"""

from __future__ import annotations

import inspect
from contextlib import AsyncExitStack
from importlib import import_module
from typing import Any, NamedTuple

from fast_domain import get_fast_domain_logger
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.api.mount_validation import split_factory
from fast_domain.ai.api.protected_resource import register_metadata_route
from fast_domain.ai.api.responses import send_json
from fast_domain.ai.config import McpExternalAuthConfig, McpMount

logger = get_fast_domain_logger(__name__)

# The body of the 503 of a stopped mount, kept byte for byte: unlike the bodies
# of ``responses.send_detail`` it has no space after the colon.
_NOT_RUNNING_BODY = b'{"detail":"MCP server is not running"}'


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
            await send_json(send, 503, _NOT_RUNNING_BODY)
            return
        await app(scope, receive, send)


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
    spec = split_factory(mount.app_factory)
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
