"""Constants and the app builder shared by the MCP mount integration tests.

``tests/integration_tests/ai/conftest.py`` imports this module before a test module
reaches ``pytest.importorskip("mcp")``, so nothing here may import ``mcp`` (or
``fast_domain.ai.api``, which does) at module level.
"""

from __future__ import annotations

from fastapi import FastAPI

RESOURCE = "https://api.example.test/mcp"
GUARD_LOGGER_NAME = "fast_domain.ai.api.auth_guard"

INIT_BODY = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1.0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def build_app() -> FastAPI:
    from fast_domain.ai.api import ai_lifespan
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    return app
