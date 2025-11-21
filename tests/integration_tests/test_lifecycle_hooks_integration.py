"""Integration tests for lifecycle hooks with real FastAPI app.

Testing Guide 参照: docs/guides/testing_guide.md
- 実際のアプリケーション起動をテスト
- 複数 lifecycle hooks の動作確認
- 起動・終了の順序検証
"""
import pytest
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.testclient import TestClient


class TestLifecycleHooksWithRealApp:
    """実際のアプリケーションでの lifecycle hooks テスト"""

    def test_app_without_lifecycle_hooks(self):
        """lifecycle hooks なしでアプリが正常に起動する"""
        from fast_domain import create_app
        
        app = create_app(lifespan=None)
        client = TestClient(app)
        
        response = client.get("/")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_app_with_single_lifecycle_hook(self):
        """単一の lifecycle hook でアプリが正常に起動する"""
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
            
            response = client.get("/")
            assert response.status_code == 200
        
        # 終了時に shutdown が実行される
        assert 'shutdown' in execution_log
        assert execution_log == ['startup', 'shutdown']

    def test_app_with_multiple_lifecycle_hooks(self):
        """複数の lifecycle hooks が正しい順序で実行される"""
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
            
            response = client.get("/")
            assert response.status_code == 200
        
        # 終了順序: 逆順（LIFO）
        assert execution_order == [
            'startup1', 'startup2', 'startup3',
            'shutdown3', 'shutdown2', 'shutdown1'
        ]

    def test_app_with_dependency_chain(self):
        """依存関係のある lifecycle hooks が正しい順序で実行される"""
        from fast_domain import _combine_lifecycle_hooks, create_app
        
        state = {'db': None, 'cache': None}
        
        @asynccontextmanager
        async def database_lifespan(app: FastAPI):
            """1番目: DB接続"""
            state['db'] = 'connected'
            yield
            state['db'] = 'disconnected'
        
        @asynccontextmanager
        async def cache_lifespan(app: FastAPI):
            """2番目: キャッシュ（DBに依存）"""
            # DB接続後にキャッシュを初期化
            assert state['db'] == 'connected', "DB must be connected first"
            state['cache'] = 'ready'
            yield
            # キャッシュを先にクローズ
            state['cache'] = 'closed'
            assert state['db'] == 'connected', "DB must still be connected"
        
        # 依存関係順に配置
        combined = _combine_lifecycle_hooks([database_lifespan, cache_lifespan])
        app = create_app(lifespan=combined)
        
        with TestClient(app) as client:
            # 起動時: DB → Cache
            assert state['db'] == 'connected'
            assert state['cache'] == 'ready'
            
            response = client.get("/")
            assert response.status_code == 200
        
        # 終了時: Cache → DB（逆順）
        assert state['cache'] == 'closed'
        assert state['db'] == 'disconnected'

    def test_app_with_stateful_lifecycle(self):
        """ステートフルな lifecycle hooks のテスト"""
        from fast_domain import _combine_lifecycle_hooks, create_app
        
        # アプリケーション状態を保持
        app_state = {'initialized': False, 'data': None}
        
        @asynccontextmanager
        async def stateful_lifespan(app: FastAPI):
            # 起動時: 初期化
            app_state['initialized'] = True
            app_state['data'] = [1, 2, 3]
            yield
            # 終了時: クリーンアップ
            app_state['initialized'] = False
            app_state['data'] = None
        
        combined = _combine_lifecycle_hooks([stateful_lifespan])
        app = create_app(lifespan=combined)
        
        with TestClient(app) as client:
            # アプリケーション実行中は初期化済み
            assert app_state['initialized'] is True
            assert app_state['data'] == [1, 2, 3]
            
            response = client.get("/")
            assert response.status_code == 200
        
        # 終了後はクリーンアップ済み
        assert app_state['initialized'] is False
        assert app_state['data'] is None


class TestLifecycleHooksErrorHandling:
    """lifecycle hooks のエラーハンドリングテスト"""

    def test_startup_error_prevents_app_from_starting(self):
        """起動時のエラーでアプリが起動しない"""
        from fast_domain import create_app
        
        @asynccontextmanager
        async def failing_lifespan(app: FastAPI):
            raise RuntimeError("Startup failed")
            yield  # pragma: no cover
        
        app = create_app(lifespan=failing_lifespan)
        
        # アプリケーション起動時にエラーが発生
        with pytest.raises(RuntimeError, match="Startup failed"):
            with TestClient(app):
                pass  # pragma: no cover

    def test_shutdown_error_is_handled(self):
        """終了時のエラーが適切に処理される"""
        from fast_domain import create_app
        
        execution_log = []
        
        @asynccontextmanager
        async def failing_shutdown_lifespan(app: FastAPI):
            execution_log.append('startup')
            yield
            execution_log.append('shutdown_start')
            raise RuntimeError("Shutdown failed")
        
        app = create_app(lifespan=failing_shutdown_lifespan)
        
        # 起動は成功するが、終了時にエラー
        with pytest.raises(RuntimeError, match="Shutdown failed"):
            with TestClient(app) as client:
                assert 'startup' in execution_log
                response = client.get("/")
                assert response.status_code == 200


class TestLifecycleHooksConfiguration:
    """config.lifecycle_hooks を使った統合テスト"""

    def test_lifecycle_hooks_from_config(self, tmp_path, monkeypatch):
        """config.lifecycle_hooks からの読み込みテスト"""
        from fast_domain import load_lifecycle_hooks
        from fast_domain.config import config
        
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
        import sys
        sys.path.insert(0, str(tmp_path))
        
        try:
            # config を設定
            original_hooks = config.lifecycle_hooks
            config.lifecycle_hooks = ['test_lifecycle_module:test_lifespan']
            
            # lifecycle hooks をロード
            combined = load_lifecycle_hooks()
            assert combined is not None
            
            # 実行確認
            from test_lifecycle_module import execution_log
            
            from fastapi import FastAPI
            app = FastAPI()
            
            # asyncio を使って実行
            import asyncio
            async def run_test():
                async with combined(app):
                    assert execution_log == ['startup']
                assert execution_log == ['startup', 'shutdown']
            
            asyncio.run(run_test())
            
        finally:
            # クリーンアップ
            config.lifecycle_hooks = original_hooks
            sys.path.remove(str(tmp_path))
