"""Unit tests for ``fast_domain.auth.bearer``."""

from __future__ import annotations

import subprocess
import sys

import pytest
from fastapi import Request

from fast_domain.auth.bearer import read_bearer_token
from tests.support.bearer_headers import BEARER_HEADER_CASES, bearer_scope


@pytest.mark.parametrize(("header_values", "expected"), BEARER_HEADER_CASES)
def test_read_bearer_token(header_values, expected):
    request = Request(bearer_scope(header_values))

    assert read_bearer_token(request) == expected


def test_bearer_module_loads_no_other_auth_module_and_no_optional_package():
    """The MCP guard imports this module at import time.

    ``fast_domain.ai.api`` must stay importable without the auth extra, so the
    module may not pull in another auth module or an optional package.
    """
    script = (
        "import sys\n"
        "import fast_domain.auth.bearer\n"
        "from fast_domain.optional_dependencies import _EXTRA_MODULES\n"
        "optional = set(_EXTRA_MODULES['all']) | {'jwt', 'cryptography'}\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name.split('.')[0] in optional\n"
        "    or (\n"
        "        name.startswith('fast_domain.auth.')\n"
        "        and name != 'fast_domain.auth.bearer'\n"
        "    )\n"
        ")\n"
        "assert not loaded, loaded\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
