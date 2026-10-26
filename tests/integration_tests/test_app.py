"""Integration tests for FastAPI application.

Integration tests for lifecycle hooks with real FastAPI app.

Testing Guide 参照: docs/guides/testing/README.md
- 実際のアプリケーション起動をテスト
- 複数 lifecycle hooks の動作確認
- 起動・終了の順序検証
"""
import sys
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client for the FastAPI app."""
    from fast_domain import create_app

    app = create_app()
    return TestClient(app)


def test_root_endpoint(client):
    """Test root endpoint."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_docs_endpoint(client):
    """Test OpenAPI docs endpoint."""
    response = client.get("/docs")
    assert response.status_code == 200


def test_openapi_json(client):
    """Test OpenAPI JSON endpoint."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    data = response.json()
    assert "openapi" in data
    assert "info" in data
    assert "paths" in data


def test_docs_and_openapi_can_be_disabled_from_config(monkeypatch):
    """Production config can remove the public docs and OpenAPI routes."""
    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config, "docs_url", None)
    monkeypatch.setattr(config, "redoc_url", None)
    monkeypatch.setattr(config, "openapi_url", None)

    app = create_app()
    local_client = TestClient(app)

    assert local_client.get("/docs").status_code == 404
    assert local_client.get("/redoc").status_code == 404
    assert local_client.get("/openapi.json").status_code == 404


@pytest.fixture
def lifecycle_module(tmp_path, monkeypatch):
    # テスト用モジュールを作成
    test_module = tmp_path / "test_lifecycle_module.py"
    test_module.write_text("""
from contextlib import asynccontextmanager
from fastapi import FastAPI

execution_log = []

@asynccontextmanager
async def test_lifespan(app: FastAPI):
    execution_log.append('startup')
    yield
    execution_log.append('shutdown')
""")
    # Python path に追加
    monkeypatch.syspath_prepend(str(tmp_path))
    yield
    # クリーンアップ
    monkeypatch.delitem(sys.modules, "test_lifecycle_module", raising=False)


class TestLifecycleHooksWithRealApp:
    """実際のアプリケーションでの lifecycle hooks テスト"""

    def test_app_with_single_lifecycle_hook(self):
        from fast_domain import create_app

        execution_log = []

        @asynccontextmanager
        async def test_lifespan(app: FastAPI):
            execution_log.append('startup')
            yield
            execution_log.append('shutdown')

        app = create_app(lifespan=test_lifespan)

        with TestClient(app) as client:
            # 起動時に startup が実行される
            assert 'startup' in execution_log
            assert client.get("/").status_code == 200

        # 終了時に shutdown が実行される
        assert 'shutdown' in execution_log
        assert execution_log == ['startup', 'shutdown']

    def test_app_with_multiple_lifecycle_hooks(self):
        from fast_domain import _combine_lifecycle_hooks, create_app

        execution_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            execution_order.append('startup1')
            yield
            execution_order.append('shutdown1')

        @asynccontextmanager
        async def lifespan2(app: FastAPI):
            execution_order.append('startup2')
            yield
            execution_order.append('shutdown2')

        @asynccontextmanager
        async def lifespan3(app: FastAPI):
            execution_order.append('startup3')
            yield
            execution_order.append('shutdown3')

        # 複数の lifecycle を統合
        combined = _combine_lifecycle_hooks([lifespan1, lifespan2, lifespan3])
        app = create_app(lifespan=combined)

        with TestClient(app) as client:
            # 起動順序: 配列の順序通り
            assert execution_order[:3] == ['startup1', 'startup2', 'startup3']
            assert client.get("/").status_code == 200

        # 終了順序: 逆順（LIFO）
        assert execution_order == [
            'startup1', 'startup2', 'startup3',
            'shutdown3', 'shutdown2', 'shutdown1'
        ]


class TestLifecycleHooksConfiguration:
    """config.lifecycle_hooks を使った統合テスト"""

    def test_lifecycle_hooks_from_config(self, lifecycle_module, monkeypatch):
        from fast_domain import load_lifecycle_hooks
        from fast_domain.config import config

        # config を設定
        monkeypatch.setattr(config, "lifecycle_hooks", ['test_lifecycle_module:test_lifespan'])

        # lifecycle hooks をロード
        combined = load_lifecycle_hooks()
        assert combined is not None

        from test_lifecycle_module import execution_log

        # 実行確認
        async def run_test():
            async with combined(FastAPI()):
                assert execution_log == ['startup']
            assert execution_log == ['startup', 'shutdown']

        # asyncio を使って実行
        import asyncio

        asyncio.run(run_test())


def test_app_loads_models_before_router_discovery(monkeypatch):
    """Tests for model loading during lazy application initialization."""
    from repom import utility

    import fast_domain

    events = []
    lifespan = object()
    app = object()

    def load_models(*, context):
        events.append(("models", context))

    def load_lifecycle_hooks():
        events.append("lifecycle")
        return lifespan

    def load_routers():
        events.append("routers")
        return []

    def create_app(**kwargs):
        events.append("create_app")
        assert kwargs == {"routers": [], "lifespan": lifespan}
        return app

    monkeypatch.setattr(fast_domain, "_app", None)
    monkeypatch.setattr(utility, "load_models", load_models)
    monkeypatch.setattr(fast_domain, "load_lifecycle_hooks", load_lifecycle_hooks)
    monkeypatch.setattr(fast_domain, "load_routers", load_routers)
    monkeypatch.setattr(fast_domain, "create_app", create_app)

    assert fast_domain.app is app
    assert events == [
        ("models", "app_initialization"),
        "lifecycle",
        "routers",
        "create_app",
    ]


def _route_paths(app):
    return {route.path for route in app.routes}


def test_create_app_fails_when_router_package_violates_allowed_prefixes_in_strict_mode(
    tmp_path, monkeypatch
):
    """A prefix violation must not yield an app that only has the built-in routes."""
    from fast_domain import create_app, load_routers
    from fast_domain.config import config
    from fast_domain.discovery import DiscoveryStrictError

    package_dir = tmp_path / "outside_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n", encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(
        config, "router_paths", [*(config.router_paths or []), package_dir.name]
    )
    monkeypatch.setattr(config, "discovery_strict", True)

    with pytest.raises(DiscoveryStrictError, match=package_dir.name):
        create_app(routers=load_routers())

    assert package_dir.name not in sys.modules


def test_create_app_keeps_other_routers_when_prefix_violation_is_lenient(
    tmp_path, caplog, monkeypatch
):
    from fast_domain import create_app, load_routers
    from fast_domain.config import config

    monkeypatch.setattr(config, "discovery_strict", False)
    expected_paths = _route_paths(create_app(routers=load_routers()))

    package_dir = tmp_path / "outside_routes"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n", encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(
        config, "router_paths", [*(config.router_paths or []), package_dir.name]
    )
    caplog.set_level("ERROR", logger="fast_domain")

    app = create_app(routers=load_routers())

    assert _route_paths(app) == expected_paths
    assert any(
        record.levelname == "ERROR" and package_dir.name in record.getMessage()
        for record in caplog.records
    )
