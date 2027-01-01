"""Fast Domain - Modular FastAPI development framework.

ドメイン単位でルーティングを管理し、簡単にサービスとして公開できる
FastAPIフレームワーク。
"""
from __future__ import annotations

import inspect
import logging
from contextlib import asynccontextmanager
from importlib import import_module
from typing import TYPE_CHECKING, Callable, Iterable

from basekit.logging import get_logger

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI

_CONFIG_DEFAULT = object()


def _get_config():
    from fast_domain.config import config

    return config


def get_fast_domain_logger(module_name: str) -> logging.Logger:
    config = _get_config()
    logger_segment = module_name.removeprefix("fast_domain.") or "__init__"
    return get_logger(
        logger_segment,
        logger_name="fast_domain",
        log_file_path=config.log_file_path,
        level=config.log_level,
        sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
        sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
    )


def _get_logger() -> logging.Logger:
    return get_fast_domain_logger(__name__)


def configure_middleware(app) -> None:
    """Attach shared middleware to the FastAPI application."""
    from fastapi.middleware.cors import CORSMiddleware

    config = _get_config()

    if config.auth.enable:
        from fast_domain.auth.csrf import CSRF_HEADER_NAME
        from fast_domain.auth.middleware import CookieCSRFMiddleware

        app.add_middleware(CookieCSRFMiddleware)

    expose_headers = list(config.cors_expose_headers)
    if config.auth.enable and config.auth.enable_cookie and CSRF_HEADER_NAME not in expose_headers:
        expose_headers.append(CSRF_HEADER_NAME)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_allow_origins,
        allow_credentials=config.cors_allow_credentials,
        allow_methods=config.cors_allow_methods,
        allow_headers=config.cors_allow_headers,
        expose_headers=expose_headers,
    )

    from fast_domain.request_body_limit import RequestBodyLimitMiddleware

    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=config.files.get_max_request_body_bytes(),
        max_json_body_bytes=config.files.get_max_json_body_bytes(),
        max_urlencoded_body_bytes=config.files.get_max_urlencoded_body_bytes(),
    )


def include_routers(app, routers: Iterable) -> None:
    """Register a sequence of routers with the FastAPI application."""
    for router in routers:
        app.include_router(router)


def create_app(
    *,
    routers: Iterable[APIRouter] | None = None,
    docs_url: str | None | object = _CONFIG_DEFAULT,
    redoc_url: str | None | object = _CONFIG_DEFAULT,
    openapi_url: str | None | object = _CONFIG_DEFAULT,
    lifespan: Callable | None = None,
) -> "FastAPI":
    """Application factory used by uvicorn entry points."""
    from fastapi import FastAPI

    from fast_domain.optional_dependencies import validate_enabled_extras

    config = _get_config()
    validate_enabled_extras(config)
    config.validate_http_security()

    # Resolve project triage rule hooks here, not in Config.init(): config loads
    # at import time, and a consumer hook module usually imports fast_domain
    # itself, which would be a circular import during config initialization.
    from fast_domain.invoke.config import resolve_task_log_triage_rule_hooks

    resolve_task_log_triage_rule_hooks(config.tasks.triage_rule_hooks)
    resolved_docs_url = config.docs_url if docs_url is _CONFIG_DEFAULT else docs_url
    resolved_redoc_url = config.redoc_url if redoc_url is _CONFIG_DEFAULT else redoc_url
    resolved_openapi_url = (
        config.openapi_url if openapi_url is _CONFIG_DEFAULT else openapi_url
    )

    app = FastAPI(
        docs_url=resolved_docs_url,
        redoc_url=resolved_redoc_url,
        openapi_url=resolved_openapi_url,
        lifespan=lifespan,
        swagger_ui_parameters={
            "docExpansion": "none",  # デフォルトで全て閉じる
        },
    )

    from fast_domain.auth.rate_limit import register_rate_limit_exception_handler

    register_rate_limit_exception_handler(app)

    configure_middleware(app)

    if getattr(getattr(config, "errorlog", None), "enable", False):
        from fast_domain.errorlog.capture import install_errorlog

        install_errorlog(app, config.errorlog)

    # Windows環境でのRange Request時のConnectionResetErrorを抑制
    @app.exception_handler(ConnectionResetError)
    async def suppress_connection_reset_error(request, exc):
        """Range Request後のクライアント切断によるConnectionResetErrorを抑制

        ブラウザやメディアプレーヤーがRange Requestでファイルを取得後、
        即座に接続を切断することがあり、その際にWindows環境で
        ConnectionResetError (WinError 10054) が発生する。
        ファイル転送自体は成功しているため、この例外は無視して良い。
        """
        _get_logger().debug(f"ConnectionResetError suppressed for {request.url.path}")
        return None

    if config.auth.enable:
        from fast_domain.files.api.routes import router as file_router

        app.include_router(file_router)

    if routers is not None:
        include_routers(app, routers)

    @app.get("/")
    async def read_root():
        return {"status": "ok"}

    return app


def load_routers() -> tuple[APIRouter, ...] | None:
    """Load project routers from configured router_paths.

    Uses fast_domain.routes.discover_routers() which reads from config.router_paths.
    """
    try:
        from fast_domain.discovery import DiscoveryStrictError
        from fast_domain.routes import discover_routers

        routers = discover_routers()
        return routers if routers else None
    except DiscoveryStrictError:
        raise
    except Exception as e:
        if _get_config().discovery_strict:
            raise
        _get_logger().error(f"Failed to load routers; no routers were registered: {e}")
        return None


def _auto_register_repom_lifecycle() -> list[Callable]:
    """Auto-register repom's lifecycle with model loading.

    Returns:
        List containing repom's lifespan (repom.database:get_lifespan_manager)
        if repom is installed, empty list otherwise.

    Note:
        This enables:
        - AsyncEngine.dispose() on FastAPI shutdown
        - Hot-reload support (e.g., Uvicorn --reload)

        Model loading is done in __getattr__ before router discovery,
        not here to ensure models are available when routers are imported.
    """
    try:
        from repom.database import get_lifespan_manager

        _get_logger().info("Auto-registered repom lifecycle (DB cleanup)")
        return [get_lifespan_manager()]
    except ImportError:
        _get_logger().debug("repom not installed, skipping auto-registration")
        return []


def load_lifecycle_hooks() -> Callable | None:
    """Load and combine lifecycle hooks from configured lifecycle_hooks.

    Automatically includes:
        - repom.database:get_lifespan_manager (if repom is installed)
        - fast_domain.db.bootstrap:postgres_bootstrap_lifespan
          if config.db.postgres_docker_auto_start=True
        - fast_domain.arq.bootstrap:redis_bootstrap_lifespan
          followed by fast_domain.arq:arq_lifespan (if config.arq.enable=True)
        - User-defined hooks from config.lifecycle_hooks

    Returns:
        Combined lifespan function if any hooks exist, None otherwise.

    Raises:
        ImportError: モジュールまたは関数が見つからない場合
        ValueError: lifecycle_hook の形式が不正な場合
    """
    config = _get_config()

    lifecycle_funcs = []

    # 1. Auto-register repom lifecycle (if available)
    lifecycle_funcs.extend(_auto_register_repom_lifecycle())

    # 2. Auto-register PostgreSQL Docker bootstrap (if enabled)
    if getattr(getattr(config, "db", None), "postgres_docker_auto_start", False) is True:
        try:
            from fast_domain.db.bootstrap import postgres_bootstrap_lifespan

            lifecycle_funcs.append(postgres_bootstrap_lifespan)
            _get_logger().info("Auto-registered PostgreSQL bootstrap lifecycle")
        except ImportError:
            _get_logger().debug(
                "repom not installed, skipping PostgreSQL bootstrap lifecycle"
            )

    # 3. Auto-register arq bootstrap and pool lifecycle (if enabled)
    if config.arq.enable:
        try:
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan
            from fast_domain.arq.lifespan import arq_lifespan
            lifecycle_funcs.append(redis_bootstrap_lifespan)
            lifecycle_funcs.append(arq_lifespan)
            _get_logger().info(
                "[OK] Auto-registered arq lifecycles: "
                "redis_bootstrap_lifespan -> arq_lifespan"
            )
        except ImportError as e:
            _get_logger().error(
                f"Failed to load arq lifecycles: {e}. "
                f"Install arq with: pip install fast-domain[arq]"
            )
            raise

    # 4. Auto-register task registry warmup (if enabled)
    if config.tasks.enable:
        from fast_domain.invoke.registry import task_registry_lifespan

        lifecycle_funcs.append(task_registry_lifespan)
        _get_logger().info("Auto-registered task registry lifecycle")

    if getattr(getattr(config, "errorlog", None), "enable", False) is True:
        from fast_domain.errorlog.capture import errorlog_lifespan

        lifecycle_funcs.append(errorlog_lifespan)
        _get_logger().info("Auto-registered errorlog lifecycle")

    # 4b. Auto-register ai feature (in-process MCP server) lifecycle (if enabled)
    if getattr(getattr(config, "ai", None), "enable", False):
        from fast_domain.ai.api import ai_lifespan

        lifecycle_funcs.append(ai_lifespan)
        _get_logger().info("Auto-registered ai (MCP) lifecycle")

    # 5. Load user-defined lifecycle hooks
    for hook in config.lifecycle_hooks:
        try:
            # 'module:function' 形式をパース
            if ':' not in hook:
                raise ValueError(
                    f"Invalid lifecycle_hook format: '{hook}'. "
                    f"Expected 'module:function'"
                )

            module_path, func_name = hook.split(':', 1)
            module = import_module(module_path)
            lifecycle_func = getattr(module, func_name)

            lifecycle_funcs.append(lifecycle_func)
            _get_logger().info(f"Loaded lifecycle hook: {hook}")
        except Exception as e:
            _get_logger().error(
                f"Failed to load lifecycle hook '{hook}': {e}",
                exc_info=True
            )
            raise  # 起動を中断

    # 6. Return combined lifecycle or None if empty
    if not lifecycle_funcs:
        return None

    return _combine_lifecycle_hooks(lifecycle_funcs)


def _lifecycle_hook_name(hook: Callable) -> str:
    """Return a readable name for a lifecycle hook, for logs and errors.

    Works for plain functions, bound methods, functools.partial and mocks,
    none of which are guaranteed to have a usable __name__.
    """
    return getattr(hook, "__qualname__", None) or repr(hook)


def _call_lifecycle_hook(lifecycle_func: Callable, app: "FastAPI"):
    """Call a lifecycle hook with the argument shape its signature declares.

    A lifecycle hook must be a callable that accepts the app as its single
    positional argument (like FastAPI's ``lifespan=``) or takes no arguments,
    and returns an async context manager. The call shape is decided once from
    the hook's signature before calling it, so the hook is never called
    twice and a TypeError raised by the hook's own body always propagates
    unchanged.
    """
    try:
        signature = inspect.signature(lifecycle_func)
    except (TypeError, ValueError):
        # Some callables (e.g. certain C callables) don't support
        # inspect.signature; assume the common FastAPI-style shape.
        return lifecycle_func(app)

    try:
        signature.bind(app)
    except TypeError:
        pass
    else:
        return lifecycle_func(app)

    try:
        signature.bind()
    except TypeError:
        pass
    else:
        return lifecycle_func()

    raise TypeError(
        f"Lifecycle hook '{_lifecycle_hook_name(lifecycle_func)}' has signature "
        f"{signature}, which accepts neither the app as a single positional "
        "argument nor no arguments. A lifecycle hook must be a callable "
        "matching one of those two shapes and returning an async context "
        "manager."
    )


def _ensure_async_context_manager(ctx, lifecycle_func: Callable):
    """Validate that a lifecycle hook returned an async context manager."""
    if not (hasattr(ctx, "__aenter__") and hasattr(ctx, "__aexit__")):
        raise TypeError(
            f"Lifecycle hook '{_lifecycle_hook_name(lifecycle_func)}' returned "
            f"{type(ctx)!r} instead of an async context manager. A lifespan "
            "factory such as 'repom.database:get_lifespan_manager' must be "
            "called, and its result (not the factory itself) registered as "
            "the hook."
        )
    return ctx


def _combine_lifecycle_hooks(
    lifecycle_funcs: list[Callable]
) -> Callable:
    """Combine multiple lifecycle functions into one.

    Args:
        lifecycle_funcs: List of lifecycle functions to combine.

    Returns:
        Combined lifecycle function.

    Note:
        - Startup: Execute in array order
        - Shutdown: every hook whose __aenter__ completed is exited exactly
          once, in reverse order (LIFO), via __aexit__(None, None, None) -
          on normal shutdown, when a later hook fails during startup, and
          when an exception (including asyncio.CancelledError) reaches the
          combined lifespan at the yield. Hooks never receive exception
          info, so cleanup written directly after a bare `yield` always
          runs. If a hook's __aexit__ raises an Exception, it is logged and
          the remaining hooks are still exited; a startup/yield exception is
          re-raised afterwards unchanged (exit errors are only logged), and
          on normal shutdown the first __aexit__ error (if any) is raised
          once every hook has been exited.
        - Supports both functions that take app argument and those that don't
    """
    @asynccontextmanager
    async def combined_lifespan(app: FastAPI):
        """Combined lifecycle manager."""
        entered: list[tuple[str, object]] = []
        pending_error: BaseException | None = None

        try:
            # Startup: 順番通りに実行
            for lifecycle_func in lifecycle_funcs:
                hook_name = _lifecycle_hook_name(lifecycle_func)
                ctx = _ensure_async_context_manager(
                    _call_lifecycle_hook(lifecycle_func, app), lifecycle_func
                )
                await ctx.__aenter__()
                entered.append((hook_name, ctx))
                _get_logger().debug(f"Lifecycle startup: {hook_name}")
        except BaseException as exc:
            pending_error = exc

        if pending_error is None:
            try:
                yield
            except BaseException as exc:
                pending_error = exc

        # Shutdown: 逆順で実行（LIFO）。各 hook には例外情報を渡さない
        exit_error: Exception | None = None
        for hook_name, ctx in reversed(entered):
            try:
                await ctx.__aexit__(None, None, None)
            except Exception as exc:
                _get_logger().error(
                    f"Lifecycle shutdown hook '{hook_name}' failed", exc_info=True
                )
                if exit_error is None:
                    exit_error = exc
            _get_logger().debug(f"Lifecycle shutdown: {hook_name}")

        if pending_error is not None:
            raise pending_error
        if exit_error is not None:
            raise exit_error

    return combined_lifespan


_app: FastAPI | None = None


def __getattr__(name: str):
    """Lazy initialization of the app instance."""
    global _app
    if name == "app":
        if _app is None:
            # 1. モデルを先にロード（ルーター読み込み前に実行）
            try:
                from repom.utility import load_models
                load_models(context="app_initialization")
                _get_logger().info("[OK] Models loaded before router discovery")
            except ImportError:
                _get_logger().debug("repom not installed, skipping model loading")

            # 2. ライフサイクルフックをロード
            lifespan_func = load_lifecycle_hooks()

            # 3. アプリを作成（load_routers() はモデルロード後に実行される）
            _app = create_app(routers=load_routers(), lifespan=lifespan_func)
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "create_app",
    "app",
    "configure_middleware",
    "get_fast_domain_logger",
    "include_routers",
]
