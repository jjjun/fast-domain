"""Fast Domain - Modular FastAPI development framework.

ドメイン単位でルーティングを管理し、簡単にサービスとして公開できる
FastAPIフレームワーク。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from importlib import import_module
from typing import Callable, Iterable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRouter

from fast_domain.shared import include_shared_routes
from fast_domain.config import config as default_config

logger = logging.getLogger(__name__)


DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def configure_middleware(app: FastAPI) -> None:
    """Attach shared middleware to the FastAPI application."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=DEFAULT_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
        allow_headers=["*"],
        expose_headers=["*"],
    )


def include_routers(app: FastAPI, routers: Iterable[APIRouter]) -> None:
    """Register a sequence of routers with the FastAPI application."""
    for router in routers:
        app.include_router(router)


def include_auth_routes(app: FastAPI) -> None:
    """Register authentication routes if auth is enabled."""
    try:
        from fast_domain.config import config
        if config.auth.enable:
            from fast_domain.auth.routes import router as auth_router
            app.include_router(auth_router)
            logger.info("Authentication routes enabled")
    except ImportError as e:
        logger.debug(f"Auth module not available: {e}")
    except Exception as e:
        logger.warning(f"Failed to load auth routes: {e}")


def create_app(
    *,
    routers: Iterable[APIRouter] | None = None,
    include_shared: bool = True,
    shared_routers: Iterable[APIRouter] | None = None,
    docs_url: str | None = "/docs",
    redoc_url: str | None = "/redoc",
    openapi_url: str | None = "/openapi.json",
    lifespan: Callable | None = None,
) -> FastAPI:
    """Application factory used by uvicorn entry points."""
    app = FastAPI(
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
        swagger_ui_parameters={
            "docExpansion": "none",  # デフォルトで全て閉じる
        },
    )

    configure_middleware(app)

    # Windows環境でのRange Request時のConnectionResetErrorを抑制
    @app.exception_handler(ConnectionResetError)
    async def suppress_connection_reset_error(request, exc):
        """Range Request後のクライアント切断によるConnectionResetErrorを抑制

        ブラウザやメディアプレーヤーがRange Requestでファイルを取得後、
        即座に接続を切断することがあり、その際にWindows環境で
        ConnectionResetError (WinError 10054) が発生する。
        ファイル転送自体は成功しているため、この例外は無視して良い。
        """
        logger.debug(f"ConnectionResetError suppressed for {request.url.path}")
        return None

    if include_shared:
        include_shared_routes(app, routers=shared_routers)

    if routers is not None:
        include_routers(app, routers)

    # Include authentication routes if enabled
    include_auth_routes(app)

    @app.get("/")
    async def read_root():
        return {"status": "ok"}

    return app


def load_routers() -> tuple[APIRouter, ...] | None:
    """Load project routers from configured router_paths.

    Uses fast_domain.routes.discover_routers() which reads from config.router_paths.
    """
    try:
        from fast_domain.routes import discover_routers

        routers = discover_routers()
        return routers if routers else None
    except Exception as e:
        logger.warning(f"Failed to load routers: {e}")
        return None


def load_lifecycle_hooks() -> Callable | None:
    """Load and combine lifecycle hooks from configured lifecycle_hooks.

    Returns:
        Combined lifespan function if configured, None otherwise.

    Raises:
        ImportError: モジュールまたは関数が見つからない場合
        ValueError: lifecycle_hook の形式が不正な場合
    """
    from fast_domain.config import config

    if not config.lifecycle_hooks:
        return None

    lifecycle_funcs = []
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
            logger.info(f"Loaded lifecycle hook: {hook}")
        except Exception as e:
            logger.error(
                f"Failed to load lifecycle hook '{hook}': {e}",
                exc_info=True
            )
            raise  # 起動を中断

    # 複数の lifecycle を統合
    return _combine_lifecycle_hooks(lifecycle_funcs)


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
        - Shutdown: Execute in reverse order (LIFO)
    """
    @asynccontextmanager
    async def combined_lifespan(app: FastAPI):
        """Combined lifecycle manager."""
        contexts = []

        # Startup: 順番通りに実行
        for lifecycle_func in lifecycle_funcs:
            ctx = lifecycle_func(app)
            await ctx.__aenter__()
            contexts.append(ctx)
            logger.debug(f"Lifecycle startup: {lifecycle_func.__name__}")

        yield

        # Shutdown: 逆順で実行（LIFO）
        for ctx in reversed(contexts):
            await ctx.__aexit__(None, None, None)
            logger.debug("Lifecycle shutdown completed")

    return combined_lifespan


_app: FastAPI | None = None


def __getattr__(name: str):
    """Lazy initialization of the app instance."""
    global _app
    if name == "app":
        if _app is None:
            lifespan_func = load_lifecycle_hooks()
            _app = create_app(routers=load_routers(), lifespan=lifespan_func)
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "create_app",
    "app",
    "configure_middleware",
    "include_routers",
]
