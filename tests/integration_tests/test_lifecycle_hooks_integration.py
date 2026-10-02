"""Integration tests for lifecycle hooks with real FastAPI app.

Testing Guide 参照: docs/guides/testing/README.md
- 実際のアプリケーション起動をテスト
- 複数 lifecycle hooks の動作確認
- 起動・終了の順序検証
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient


class TestLifecycleHooksWithRealApp:
    """実際のアプリケーションでの lifecycle hooks テスト"""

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
            from fastapi import FastAPI
            from test_lifecycle_module import execution_log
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
