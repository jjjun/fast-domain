"""Unit tests for lifecycle hooks functionality.

Testing Guide 参照: docs/guides/testing_guide.md
- Mock を使用した高速なロジックテスト
- load_lifecycle_hooks() のエラーハンドリング
- _combine_lifecycle_hooks() の順序検証
"""
from unittest.mock import MagicMock, patch
import pytest
from contextlib import asynccontextmanager


class TestLoadLifecycleHooks:
    """load_lifecycle_hooks() のテスト"""

    @patch('fast_domain._auto_register_repom_lifecycle')
    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_empty(self, mock_config, mock_repom_register):
        """空の lifecycle_hooks の場合は None を返す"""
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = False  # Arq 自動登録を無効化
        mock_repom_register.return_value = []  # repom not installed

        result = load_lifecycle_hooks()

        assert result is None

    @patch('fast_domain.import_module')
    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_single(self, mock_config, mock_import):
        """単一の lifecycle hook を正しくロードする"""
        from fast_domain import load_lifecycle_hooks

        # Mock の設定
        mock_config.lifecycle_hooks = ['test.module:test_func']
        mock_config.arq.enable = False  # Arq 自動登録を無効化

        mock_module = MagicMock()
        mock_func = MagicMock()
        mock_module.test_func = mock_func
        mock_import.return_value = mock_module

        # 実行
        result = load_lifecycle_hooks()

        # 検証
        assert result is not None
        mock_import.assert_called_once_with('test.module')

    @patch('fast_domain.import_module')
    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_multiple(self, mock_config, mock_import):
        """複数の lifecycle hooks を正しくロードする"""
        from fast_domain import load_lifecycle_hooks

        # Mock の設定
        mock_config.lifecycle_hooks = [
            'test.module1:func1',
            'test.module2:func2',
        ]
        mock_config.arq.enable = False  # Arq 自動登録を無効化

        mock_module1 = MagicMock()
        mock_func1 = MagicMock()
        mock_module1.func1 = mock_func1

        mock_module2 = MagicMock()
        mock_func2 = MagicMock()
        mock_module2.func2 = mock_func2

        mock_import.side_effect = [mock_module1, mock_module2]

        # 実行
        result = load_lifecycle_hooks()

        # 検証
        assert result is not None
        assert mock_import.call_count == 2

    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_invalid_format(self, mock_config):
        """不正な形式の場合は ValueError を raise する"""
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ['invalid_format_without_colon']
        mock_config.arq.enable = False  # Arq 自動登録を無効化

        with pytest.raises(ValueError) as exc_info:
            load_lifecycle_hooks()

        assert 'Invalid lifecycle_hook format' in str(exc_info.value)
        assert 'Expected \'module:function\'' in str(exc_info.value)

    @patch('fast_domain.import_module')
    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_module_not_found(self, mock_config, mock_import):
        """モジュールが存在しない場合は ImportError を raise する"""
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ['nonexistent.module:func']
        mock_config.arq.enable = False  # Arq 自動登録を無効化
        mock_import.side_effect = ImportError("No module named 'nonexistent'")

        with pytest.raises(ImportError):
            load_lifecycle_hooks()

    @patch('fast_domain.import_module')
    @patch('fast_domain.config.config')
    def test_load_lifecycle_hooks_function_not_found(self, mock_config, mock_import):
        """関数が存在しない場合は AttributeError を raise する"""
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ['test.module:nonexistent_func']
        mock_config.arq.enable = False  # Arq 自動登録を無効化

        mock_module = MagicMock(spec=[])  # 空の spec で属性が存在しないことを示す
        mock_import.return_value = mock_module

        with pytest.raises(AttributeError):
            load_lifecycle_hooks()


class TestCombineLifecycleHooks:
    """_combine_lifecycle_hooks() のテスト"""

    @pytest.mark.asyncio
    async def test_combine_lifecycle_hooks_single(self):
        """単一の lifecycle hook が正しく動作する"""
        from fast_domain import _combine_lifecycle_hooks
        from fastapi import FastAPI

        # テスト用 lifecycle 関数
        startup_called = []
        shutdown_called = []

        @asynccontextmanager
        async def test_lifespan(app: FastAPI):
            startup_called.append(1)
            yield
            shutdown_called.append(1)

        # 統合
        combined = _combine_lifecycle_hooks([test_lifespan])

        # 実行
        app = FastAPI()
        async with combined(app):
            assert len(startup_called) == 1
            assert len(shutdown_called) == 0

        # 終了後
        assert len(startup_called) == 1
        assert len(shutdown_called) == 1

    @pytest.mark.asyncio
    async def test_combine_lifecycle_hooks_multiple_order(self):
        """複数の lifecycle hooks が正しい順序で実行される"""
        from fast_domain import _combine_lifecycle_hooks
        from fastapi import FastAPI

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

        # 統合
        combined = _combine_lifecycle_hooks([lifespan1, lifespan2, lifespan3])

        # 実行
        app = FastAPI()
        async with combined(app):
            # 起動順序: 配列の順序通り
            assert execution_order == ['startup1', 'startup2', 'startup3']

        # 終了順序: 逆順（LIFO）
        assert execution_order == [
            'startup1', 'startup2', 'startup3',
            'shutdown3', 'shutdown2', 'shutdown1'
        ]

    @pytest.mark.asyncio
    async def test_combine_lifecycle_hooks_empty_list(self):
        """空のリストでもエラーにならない"""
        from fast_domain import _combine_lifecycle_hooks
        from fastapi import FastAPI

        # 空のリストで統合
        combined = _combine_lifecycle_hooks([])

        # 実行（エラーにならないことを確認）
        app = FastAPI()
        async with combined(app):
            pass  # 何も起こらない


class TestLifecycleHooksIntegration:
    """lifecycle hooks の統合テスト（Unit レベル）"""

    @patch('fast_domain.import_module')
    @patch('fast_domain.config.config')
    @pytest.mark.asyncio
    async def test_full_lifecycle_flow(self, mock_config, mock_import):
        """load → combine → 実行の全フロー"""
        from fast_domain import load_lifecycle_hooks
        from fastapi import FastAPI

        execution_log = []

        # テスト用 lifecycle 関数
        @asynccontextmanager
        async def test_lifespan(app: FastAPI):
            execution_log.append('startup')
            yield
            execution_log.append('shutdown')

        # Mock の設定
        mock_config.lifecycle_hooks = ['test.module:test_lifespan']
        mock_config.arq.enable = False  # Arq 自動登録を無効化
        mock_module = MagicMock()
        mock_module.test_lifespan = test_lifespan
        mock_import.return_value = mock_module

        # 実行
        combined = load_lifecycle_hooks()
        assert combined is not None

        app = FastAPI()
        async with combined(app):
            assert execution_log == ['startup']

        assert execution_log == ['startup', 'shutdown']
