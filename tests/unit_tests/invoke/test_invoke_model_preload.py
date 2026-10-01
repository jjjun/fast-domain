import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

from fast_domain.invoke import invoke_runner


def test_invoke_runner_configures_logging_before_installing_errorlog(
    monkeypatch, tmp_path
):
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "output.json"
    input_path.write_text(json.dumps({"task_name": "test"}), encoding="utf-8")
    calls: list[str] = []
    logging_capture = SimpleNamespace(stop=lambda: calls.append("stop"))

    monkeypatch.setattr(
        invoke_runner,
        "get_fast_domain_logger",
        lambda _module_name: calls.append("configure"),
    )
    monkeypatch.setattr(
        "fast_domain.errorlog.capture.install_errorlog_logging",
        lambda _settings: calls.append("install") or logging_capture,
    )
    monkeypatch.setattr(
        invoke_runner,
        "_execute_from_payload",
        lambda _payload: SimpleNamespace(to_dict=lambda: {"status": "ok"}),
    )
    monkeypatch.setattr("fast_domain.config.config.errorlog.enable", True)
    monkeypatch.setattr(
        sys,
        "argv",
        ["invoke_runner", "--input", str(input_path), "--output", str(output_path)],
    )

    assert invoke_runner.main() == 0
    assert calls == ["configure", "install", "stop"]


def test_invoke_runner_import_preloads_auth_models_before_tasklog_models():
    repo_root = Path(__file__).resolve().parents[3]
    src_path = repo_root / "src"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(src_path), str(repo_root), env.get("PYTHONPATH", "")]
    )
    script = textwrap.dedent(
        """
        import json
        import sys

        from repom.database import Base
        from sqlalchemy import ForeignKey, Integer
        from sqlalchemy.orm import Mapped, configure_mappers, mapped_column, relationship

        import fast_domain.invoke.invoke_runner  # noqa: F401

        class InvokePreloadConsumer(Base):
            __tablename__ = "invoke_preload_consumers"

            id: Mapped[int] = mapped_column(Integer, primary_key=True)
            user_id: Mapped[int] = mapped_column(ForeignKey("auth_users.id"))
            user = relationship("User")

        configure_mappers()

        module_names = list(sys.modules)
        print(
            json.dumps(
                {
                    "auth_models": module_names.index("fast_domain.auth.models"),
                    "invoke_models": module_names.index("fast_domain.invoke.models"),
                }
            )
        )
        """
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=repo_root,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    payload = json.loads(completed.stdout.strip().splitlines()[-1])

    assert payload["auth_models"] < payload["invoke_models"]


def test_invoke_runner_task_ref_loads_configured_models_before_tasklog_query(tmp_path):
    package_dir = tmp_path / "consumer"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "models_a.py").write_text(
        textwrap.dedent(
            """
            from sqlalchemy import ForeignKey, Integer
            from sqlalchemy.orm import Mapped, mapped_column, relationship

            from repom.database import Base


            class ConsumerA(Base):
                __tablename__ = "invoke_runner_consumer_a"

                id: Mapped[int] = mapped_column(Integer, primary_key=True)
                consumer_b_id: Mapped[int] = mapped_column(
                    ForeignKey("invoke_runner_consumer_b.id")
                )
                consumer_b: Mapped["ConsumerB"] = relationship("ConsumerB")
            """
        ),
        encoding="utf-8",
    )
    (package_dir / "models_b.py").write_text(
        textwrap.dedent(
            """
            from sqlalchemy import Integer
            from sqlalchemy.orm import Mapped, mapped_column

            from repom.database import Base


            class ConsumerB(Base):
                __tablename__ = "invoke_runner_consumer_b"

                id: Mapped[int] = mapped_column(Integer, primary_key=True)
            """
        ),
        encoding="utf-8",
    )
    (package_dir / "tasks.py").write_text(
        textwrap.dedent(
            """
            from consumer.models_a import ConsumerA  # noqa: F401
            from fast_domain.invoke import task


            @task(track=True)
            def process(c):
                print("task body executed")
            """
        ),
        encoding="utf-8",
    )

    repo_root = Path(__file__).resolve().parents[3]
    src_path = repo_root / "src"
    env = os.environ.copy()
    env["EXEC_ENV"] = "test"
    env.pop("CONFIG_HOOK", None)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(tmp_path), str(src_path), str(repo_root), env.get("PYTHONPATH", "")]
    )
    script = textwrap.dedent(
        """
        import json

        from repom.config import config as repom_config

        repom_config.model_locations = [
            "consumer.models_a",
            "consumer.models_b",
        ]
        repom_config.allowed_package_prefixes.add("consumer.")

        from fast_domain.invoke import invoke_runner
        from fast_domain.invoke.models import TaskLog
        from repom.database import get_reusable_sync_transaction

        with get_reusable_sync_transaction() as session:
            TaskLog.__table__.create(bind=session.bind, checkfirst=True)

        def fallback_task_discovery():
            raise AssertionError("task_ref path must not use task discovery")

        invoke_runner.list_tasks_from_config = fallback_task_discovery
        result = invoke_runner._execute_from_payload(
            {
                "task_name": "process",
                "task_ref": {
                    "module": "consumer.tasks",
                    "body_qualname": "process",
                },
                "kwargs": {},
                "require_api_enabled": False,
                "tracking_mode": "task",
            }
        )

        with get_reusable_sync_transaction() as session:
            task_log_count = session.query(TaskLog).filter_by(task_name="process").count()

        print(json.dumps({"status": result.status, "task_log_count": task_log_count}))
        """
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=repo_root,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    payload = json.loads(completed.stdout.strip().splitlines()[-1])

    assert payload == {"status": "success", "task_log_count": 1}
