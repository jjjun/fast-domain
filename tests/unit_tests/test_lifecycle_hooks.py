from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


class TestAutoRegisterRepomLifecycle:
    @pytest.mark.asyncio
    async def test_repom_lifecycle_disposes_engines_on_shutdown(self):
        from fastapi import FastAPI

        from fast_domain import _auto_register_repom_lifecycle, _combine_lifecycle_hooks

        with patch(
            "repom.database._db_manager.dispose_all", new_callable=AsyncMock
        ) as mock_dispose_all:
            combined = _combine_lifecycle_hooks(_auto_register_repom_lifecycle())

            async with combined(FastAPI()):
                mock_dispose_all.assert_not_awaited()

            mock_dispose_all.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_repom_lifecycle_disposed_when_later_hook_fails_at_startup(self):
        """repom lifespan の後続 hook が起動失敗しても dispose_all は必ず1回呼ばれる"""
        from fastapi import FastAPI

        from fast_domain import _auto_register_repom_lifecycle, _combine_lifecycle_hooks

        @asynccontextmanager
        async def failing_hook(app: FastAPI):
            raise RuntimeError("boom")
            yield  # pragma: no cover

        with patch(
            "repom.database._db_manager.dispose_all", new_callable=AsyncMock
        ) as mock_dispose_all:
            combined = _combine_lifecycle_hooks(
                [*_auto_register_repom_lifecycle(), failing_hook]
            )

            with pytest.raises(RuntimeError, match="boom"):
                async with combined(FastAPI()):
                    pass  # pragma: no cover

            mock_dispose_all.assert_awaited_once()


class TestLoadLifecycleHooks:
    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_empty(self, mock_config, mock_repom_register):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False
        mock_repom_register.return_value = []

        assert load_lifecycle_hooks() is None

    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_auto_registers_arq(self, mock_config, mock_repom_register):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = True
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False
        mock_repom_register.return_value = []

        with patch("fast_domain.arq.bootstrap.redis_bootstrap_lifespan"), patch(
            "fast_domain.arq.lifespan.arq_lifespan"
        ):
            assert load_lifecycle_hooks() is not None

    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_auto_registers_task_registry(self, mock_config, mock_repom_register):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = False
        mock_config.tasks.enable = True
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False
        mock_repom_register.return_value = []

        combined = load_lifecycle_hooks()

        assert combined is not None

    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_auto_registers_errorlog(self, mock_config, mock_repom_register):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False
        mock_config.errorlog.enable = True
        mock_repom_register.return_value = []

        with patch("fast_domain.errorlog.capture.errorlog_lifespan"):
            assert load_lifecycle_hooks() is not None

    @patch("fast_domain.import_module")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_single(self, mock_config, mock_import):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ["test.module:test_func"]
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False

        mock_module = MagicMock()
        mock_module.test_func = MagicMock()
        mock_import.return_value = mock_module

        assert load_lifecycle_hooks() is not None
        mock_import.assert_called_once_with("test.module")

    @pytest.mark.asyncio
    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    async def test_load_lifecycle_hooks_repom_factory_fails_at_startup(
        self, mock_config, mock_repom_register
    ):
        """config.lifecycle_hooks に factory (未呼び出し) を登録すると明確なエラーになる"""
        from fastapi import FastAPI

        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ["repom.database:get_lifespan_manager"]
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False
        mock_repom_register.return_value = []

        combined = load_lifecycle_hooks()
        assert combined is not None

        with pytest.raises(TypeError, match="get_lifespan_manager"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_invalid_format(self, mock_config):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = ["invalid"]
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = False
        mock_config.ai.enable = False

        with pytest.raises(ValueError):
            load_lifecycle_hooks()

    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_auto_registers_postgres_bootstrap(
        self, mock_config, mock_repom_register
    ):
        from fast_domain import load_lifecycle_hooks

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = False
        mock_config.tasks.enable = False
        mock_config.db.postgres_docker_auto_start = True
        mock_config.ai.enable = False
        mock_repom_register.return_value = []

        with patch("fast_domain.db.bootstrap.postgres_bootstrap_lifespan"):
            assert load_lifecycle_hooks() is not None

    @patch("fast_domain._auto_register_repom_lifecycle")
    @patch("fast_domain.config.config")
    def test_load_lifecycle_hooks_registers_bootstrap_before_arq_and_tasks(
        self, mock_config, mock_repom_register
    ):
        from fast_domain import load_lifecycle_hooks

        repom_lifespan = MagicMock()
        postgres_lifespan = MagicMock()
        redis_lifespan = MagicMock()
        arq_lifespan = MagicMock()
        task_lifespan = MagicMock()

        mock_config.lifecycle_hooks = []
        mock_config.arq.enable = True
        mock_config.tasks.enable = True
        mock_config.db.postgres_docker_auto_start = True
        mock_config.ai.enable = False
        mock_repom_register.return_value = [repom_lifespan]

        with patch(
            "fast_domain.db.bootstrap.postgres_bootstrap_lifespan",
            postgres_lifespan,
        ):
            with patch(
                "fast_domain.arq.bootstrap.redis_bootstrap_lifespan",
                redis_lifespan,
            ):
                with patch("fast_domain.arq.lifespan.arq_lifespan", arq_lifespan):
                    with patch(
                        "fast_domain.invoke.registry.task_registry_lifespan",
                        task_lifespan,
                    ):
                        with patch(
                            "fast_domain._combine_lifecycle_hooks",
                            return_value="combined",
                        ) as combine:
                            assert load_lifecycle_hooks() == "combined"

        funcs = combine.call_args.args[0]
        assert funcs == [
            repom_lifespan,
            postgres_lifespan,
            redis_lifespan,
            arq_lifespan,
            task_lifespan,
        ]


class TestCombineLifecycleHooks:
    @pytest.mark.asyncio
    async def test_combine_lifecycle_hooks_multiple_order(self):
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        execution_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            execution_order.append("startup1")
            yield
            execution_order.append("shutdown1")

        @asynccontextmanager
        async def lifespan2(app: FastAPI):
            execution_order.append("startup2")
            yield
            execution_order.append("shutdown2")

        combined = _combine_lifecycle_hooks([lifespan1, lifespan2])

        async with combined(FastAPI()):
            assert execution_order == ["startup1", "startup2"]

        assert execution_order == ["startup1", "startup2", "shutdown2", "shutdown1"]

    @pytest.mark.asyncio
    async def test_hook_call_raising_typeerror_is_called_once(self):
        """hook 自身の呼び出しが TypeError を発生させても再試行せず、そのまま伝播する"""
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        call_count = 0

        def failing_hook(app):
            nonlocal call_count
            call_count += 1
            raise TypeError("boom")

        combined = _combine_lifecycle_hooks([failing_hook])

        with pytest.raises(TypeError, match="boom"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert call_count == 1

    @pytest.mark.asyncio
    async def test_third_hook_failing_on_enter_unwinds_earlier_hooks_in_reverse(self):
        """3番目の hook が __aenter__ で失敗した場合、2番目→1番目の順で exit が実行される

        (bare yield: try/finally で囲んでいない hook でも cleanup が必ず走ることを確認する)
        """
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        execution_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            execution_order.append("startup1")
            yield
            execution_order.append("shutdown1")

        @asynccontextmanager
        async def lifespan2(app: FastAPI):
            execution_order.append("startup2")
            yield
            execution_order.append("shutdown2")

        @asynccontextmanager
        async def failing_lifespan3(app: FastAPI):
            execution_order.append("startup3")
            raise RuntimeError("hook3 failed to start")
            yield  # pragma: no cover

        combined = _combine_lifecycle_hooks([lifespan1, lifespan2, failing_lifespan3])

        with pytest.raises(RuntimeError, match="hook3 failed to start"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert execution_order == [
            "startup1", "startup2", "startup3", "shutdown2", "shutdown1"
        ]

    @pytest.mark.asyncio
    async def test_exception_at_yield_reaches_every_hook_exit_in_reverse(self):
        """combined lifespan の yield で発生した例外は hook には渡らず、全 hook の
        exit (cleanup) が逆順で必ず実行され、元の例外がそのまま伝播する

        (bare yield: try/finally で囲んでいない hook でも cleanup が必ず走ることを確認する)
        """
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        exit_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            yield
            exit_order.append("hook1")

        @asynccontextmanager
        async def lifespan2(app: FastAPI):
            yield
            exit_order.append("hook2")

        combined = _combine_lifecycle_hooks([lifespan1, lifespan2])

        with pytest.raises(RuntimeError, match="boom"):
            async with combined(FastAPI()):
                raise RuntimeError("boom")

        assert exit_order == ["hook2", "hook1"]

    @pytest.mark.asyncio
    async def test_zero_arg_and_app_hooks_work_two_arg_hook_fails_contract(self):
        """引数なし/app 引数の hook は動作し、2引数を要求する hook は契約違反で失敗する

        (bare yield: 契約違反で失敗しても、先に entered した hook の cleanup は必ず走る)
        """
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        execution_order = []

        @asynccontextmanager
        async def zero_arg_hook():
            execution_order.append("startup_zero")
            yield
            execution_order.append("shutdown_zero")

        @asynccontextmanager
        async def app_hook(app: FastAPI):
            execution_order.append("startup_app")
            yield
            execution_order.append("shutdown_app")

        @asynccontextmanager
        async def two_arg_hook(app, extra):
            yield  # pragma: no cover

        combined = _combine_lifecycle_hooks([zero_arg_hook, app_hook, two_arg_hook])

        with pytest.raises(TypeError, match="two_arg_hook"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert execution_order == [
            "startup_zero", "startup_app", "shutdown_app", "shutdown_zero"
        ]

    @pytest.mark.asyncio
    async def test_class_based_hook_aexit_receives_no_exc_info_on_startup_failure(self):
        """後続 hook が起動失敗しても、先に entered した class-based hook の
        __aexit__ には例外情報が渡らない ((None, None, None) で呼ばれる)"""
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        class RecordingContextManager:
            def __init__(self):
                self.aexit_args = None

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                self.aexit_args = (exc_type, exc, tb)
                return False

        recorder = RecordingContextManager()

        def recording_hook(app):
            return recorder

        @asynccontextmanager
        async def failing_hook(app: FastAPI):
            raise RuntimeError("boom")
            yield  # pragma: no cover

        combined = _combine_lifecycle_hooks([recording_hook, failing_hook])

        with pytest.raises(RuntimeError, match="boom"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert recorder.aexit_args == (None, None, None)

    @pytest.mark.asyncio
    async def test_class_based_hook_aexit_receives_no_exc_info_at_yield(self):
        """combined lifespan の yield で例外が発生しても、class-based hook の
        __aexit__ には例外情報が渡らない ((None, None, None) で呼ばれる)"""
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        class RecordingContextManager:
            def __init__(self):
                self.aexit_args = None

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                self.aexit_args = (exc_type, exc, tb)
                return False

        recorder = RecordingContextManager()

        def recording_hook(app):
            return recorder

        combined = _combine_lifecycle_hooks([recording_hook])

        with pytest.raises(RuntimeError, match="boom"):
            async with combined(FastAPI()):
                raise RuntimeError("boom")

        assert recorder.aexit_args == (None, None, None)

    @pytest.mark.asyncio
    async def test_hook_aexit_error_does_not_stop_earlier_cleanup_and_propagates_on_normal_shutdown(
        self,
    ):
        """hook の __aexit__ が例外を送出しても、先に entered した hook の cleanup は
        止まらない。正常終了時は、全 hook の exit 後にその exit error が伝播する"""
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        execution_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            execution_order.append("startup1")
            yield
            execution_order.append("shutdown1")

        class FailingExitContextManager:
            async def __aenter__(self):
                execution_order.append("startup2")
                return self

            async def __aexit__(self, exc_type, exc, tb):
                execution_order.append("shutdown2")
                raise ValueError("exit boom")

        def failing_exit_hook(app):
            return FailingExitContextManager()

        combined = _combine_lifecycle_hooks([lifespan1, failing_exit_hook])

        with pytest.raises(ValueError, match="exit boom"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert execution_order == ["startup1", "startup2", "shutdown2", "shutdown1"]

    @pytest.mark.asyncio
    async def test_hook_aexit_error_does_not_stop_earlier_cleanup_startup_error_wins(self):
        """startup 失敗時は、途中の hook の __aexit__ が例外を送出してもログのみに
        留まり、元の startup error がそのまま伝播する。cleanup 自体も止まらない"""
        from fastapi import FastAPI

        from fast_domain import _combine_lifecycle_hooks

        execution_order = []

        @asynccontextmanager
        async def lifespan1(app: FastAPI):
            execution_order.append("startup1")
            yield
            execution_order.append("shutdown1")

        class FailingExitContextManager:
            async def __aenter__(self):
                execution_order.append("startup2")
                return self

            async def __aexit__(self, exc_type, exc, tb):
                execution_order.append("shutdown2")
                raise ValueError("exit boom")

        def failing_exit_hook(app):
            return FailingExitContextManager()

        @asynccontextmanager
        async def failing_startup_hook(app: FastAPI):
            raise RuntimeError("startup boom")
            yield  # pragma: no cover

        combined = _combine_lifecycle_hooks(
            [lifespan1, failing_exit_hook, failing_startup_hook]
        )

        with pytest.raises(RuntimeError, match="startup boom"):
            async with combined(FastAPI()):
                pass  # pragma: no cover

        assert execution_order == ["startup1", "startup2", "shutdown2", "shutdown1"]
