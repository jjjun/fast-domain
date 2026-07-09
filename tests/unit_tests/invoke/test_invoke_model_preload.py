import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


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
