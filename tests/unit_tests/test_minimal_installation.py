import os
import subprocess
import sys
import textwrap
from pathlib import Path


def test_minimal_installation_without_optional_dependencies(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    src_path = repo_root / "src"
    env = os.environ.copy()
    env["EXEC_ENV"] = "test"
    env["CONFIG_HOOK"] = ""
    env["PYTHONPATH"] = os.pathsep.join(
        [str(src_path), str(repo_root), env.get("PYTHONPATH", "")]
    )
    script = textwrap.dedent(
        """
        import sys
        from importlib.abc import MetaPathFinder

        from fast_domain.optional_dependencies import _EXTRA_MODULES

        blocked_modules = {
            module
            for modules in _EXTRA_MODULES.values()
            for module in modules
        } | {"cryptography", "jwt"}


        class OptionalDependencyBlocker(MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if any(
                    fullname == module or fullname.startswith(f"{module}.")
                    for module in blocked_modules
                ):
                    raise ModuleNotFoundError(
                        f"No module named {fullname!r}", name=fullname
                    )
                return None


        sys.meta_path.insert(0, OptionalDependencyBlocker())

        from fast_domain import create_app

        app = create_app()
        from fast_domain.config import config

        assert config.info.enable is False
        assert "/info" not in {route.path for route in app.routes}

        from pathlib import Path

        from fast_domain.security_check import (
            SecurityCheckContext,
            get_builtin_security_checks,
            run_security_checks,
        )

        checks = get_builtin_security_checks()
        results = run_security_checks(
            checks,
            SecurityCheckContext(exec_env="prod", is_prod=True, root_path=Path.cwd()),
        )
        assert checks
        assert next(result for result in results if result.label == "auth key files").detail == (
            "skipped: auth.enable is False"
        )
        assert next(
            result for result in results if result.label == "auth production safety"
        ).detail == "skipped: auth.enable is False"
        assert next(
            result for result in results if result.label == "auth tenant mount isolation"
        ).detail == "skipped: auth.enable is False"

        from fast_domain.invoke.models import TaskLog
        from sqlalchemy.orm import configure_mappers

        configure_mappers()
        assert TaskLog.__tablename__ == "task_logs"

        from fast_domain.auth.config import AuthConfig
        from fast_domain.optional_dependencies import MissingOptionalDependencyError

        try:
            AuthConfig(
                enable=True,
                algorithm="RS256",
                private_key="private",
                public_key="public",
            ).validate_production_safety(exec_env="test")
        except MissingOptionalDependencyError as exc:
            assert "pip install fast-domain[auth]" in str(exc)
        else:
            raise AssertionError("RS256 validation must require cryptography")
        """
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
