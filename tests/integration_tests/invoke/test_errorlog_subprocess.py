import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

from sqlalchemy import create_engine

from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke.models import TaskLog


def test_invoke_subprocess_flushes_captured_task_error(tmp_path):
    repo_root = Path(__file__).resolve().parents[3]
    src_path = repo_root / "src"
    db_path = tmp_path / "errorlog.sqlite3"
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "output.json"
    (tmp_path / "errorlog_hook.py").write_text(
        textwrap.dedent(
            """
            from fast_domain.config_hook import hook_config as default_hook_config


            def hook_config(config):
                config = default_hook_config(config)
                if config.package_name == "fast_domain":
                    config.errorlog.enable = True
                return config
            """
        ),
        encoding="utf-8",
    )
    (tmp_path / "errorlog_tasks.py").write_text(
        textwrap.dedent(
            """
            import time

            from fast_domain.errorlog.capture import ErrorLogCapture
            from fast_domain.invoke import task


            _persist = ErrorLogCapture._persist


            def _slow_persist(self, batch):
                time.sleep(0.5)
                _persist(self, batch)


            ErrorLogCapture._persist = _slow_persist


            @task(track=True)
            def fail(c):
                raise RuntimeError("token=child-secret")
            """
        ),
        encoding="utf-8",
    )
    input_path.write_text(
        json.dumps(
            {
                "task_name": "fail",
                "task_ref": {
                    "module": "errorlog_tasks",
                    "body_qualname": "fail",
                },
                "kwargs": {},
                "require_api_enabled": False,
                "tracking_mode": "task",
            }
        ),
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["CONFIG_HOOK"] = "errorlog_hook:hook_config"
    env["EXEC_ENV"] = "test"
    env["SQLITE_USE_FILE_DB"] = "1"
    env["SQLITE_DB_PATH"] = str(tmp_path)
    env["SQLITE_DB_FILE"] = db_path.name
    env["PYTHONPATH"] = os.pathsep.join(
        [str(tmp_path), str(src_path), str(repo_root), env.get("PYTHONPATH", "")]
    )

    engine = create_engine(f"sqlite:///{db_path}")
    TaskLog.__table__.create(bind=engine, checkfirst=True)
    ErrorLog.__table__.create(bind=engine, checkfirst=True)
    engine.dispose()

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "fast_domain.invoke.invoke_runner",
            "--input",
            str(input_path),
            "--output",
            str(output_path),
        ],
        cwd=repo_root,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    assert json.loads(output_path.read_text(encoding="utf-8"))["status"] == "error"
    assert completed.returncode == 0
    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT source, traceback, message FROM error_logs "
            "WHERE logger_name = 'fast_domain.invoke.tracking'"
        ).fetchone()

    assert row is not None
    assert row[0] == "internal"
    assert row[1] is not None
    assert "child-secret" not in row[2]
    assert "child-secret" not in row[1]
