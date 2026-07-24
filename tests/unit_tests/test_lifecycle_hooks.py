from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch

import pytest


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
