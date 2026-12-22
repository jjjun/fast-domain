"""The stdio entry point must not load the HTTP wiring in ``fast_domain.ai.api``.

See ``docs/guides/ai/README.md`` (the ``stdio.py`` and ``startup.py`` entries of
the architecture section).
"""

from __future__ import annotations

import subprocess
import sys

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")


def _run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )


def test_stdio_import_does_not_load_the_http_wiring():
    script = (
        "import sys\n"
        "import fast_domain.ai.stdio\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name.startswith('fast_domain.ai.api')\n"
        ")\n"
        "assert not loaded, loaded\n"
    )

    result = _run(script)

    assert result.returncode == 0, result.stderr


def test_startup_import_does_not_load_mcp_or_the_http_wiring():
    script = (
        "import sys\n"
        "import fast_domain.ai.startup\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name == 'mcp'\n"
        "    or name.startswith(('mcp.', 'fast_domain.ai.api'))\n"
        ")\n"
        "assert not loaded, loaded\n"
    )

    result = _run(script)

    assert result.returncode == 0, result.stderr


def test_http_wiring_reexports_the_startup_functions():
    from fast_domain.ai import api, startup

    assert api.register_ai_tools is startup.register_ai_tools
    assert api.validate_server_settings is startup.validate_server_settings
    assert {"register_ai_tools", "validate_server_settings"} <= set(api.__all__)


@pytest.mark.parametrize("module", ["toolset", "factories"])
def test_light_modules_do_not_load_mcp_or_the_http_wiring(module):
    script = (
        "import sys\n"
        f"import fast_domain.ai.{module}\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name == 'mcp'\n"
        "    or name.startswith(('mcp.', 'fast_domain.ai.api'))\n"
        ")\n"
        "assert not loaded, loaded\n"
    )

    result = _run(script)

    assert result.returncode == 0, result.stderr


def test_entry_import_does_not_load_the_http_wiring():
    script = (
        "import sys\n"
        "import fast_domain.ai.entry\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name.startswith('fast_domain.ai.api')\n"
        ")\n"
        "assert not loaded, loaded\n"
    )

    result = _run(script)

    assert result.returncode == 0, result.stderr
