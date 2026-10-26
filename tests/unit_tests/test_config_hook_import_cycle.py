"""repom.config loads the config hook while it is still importing.

Anything ``fast_domain.config_hook`` imports must therefore not import
``repom.config`` at module level, or ``import repom`` fails with
``ConfigHookLoadError``. The checks run in fresh interpreters because the test
process has already imported repom.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

IMPORT_ORDERS = {
    "repom-first": (
        "import repom; import fast_domain; "
        "from fast_domain import create_app; create_app()"
    ),
    "fast-domain-first": (
        "import fast_domain; import repom; "
        "from fast_domain import create_app; create_app()"
    ),
}


@pytest.mark.parametrize("code", IMPORT_ORDERS.values(), ids=IMPORT_ORDERS.keys())
def test_repom_and_fast_domain_import_under_checkout_config_hook(code: str) -> None:
    env = {
        **os.environ,
        "CONFIG_HOOK": "fast_domain.config_hook:hook_config",
        "EXEC_ENV": "test",
        # create_app() validates the auth secret. The checkout .env supplies one
        # locally, but CI has no .env and the conftest value never reaches a
        # child process, so pass the same test secret explicitly.
        "FAST_DOMAIN_AUTH_SECRET_KEY": "test-auth-secret-key-with-at-least-32-bytes",
    }

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "ConfigHookLoadError" not in result.stderr


def test_hook_config_alembic_script_location_matches_repom_constant() -> None:
    from repom.alembic.constants import SCRIPT_LOCATION
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    config = hook_config(RepomConfig())

    assert config.alembic_script_location == SCRIPT_LOCATION
