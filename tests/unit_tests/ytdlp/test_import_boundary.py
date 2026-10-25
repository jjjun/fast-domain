"""The yt-dlp execution layer must stay free of application dependencies.

See `docs/guides/ytdlp/README.md` ("Import boundary").
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import fast_domain.process_control as process_control
import fast_domain.ytdlp as ytdlp

FORBIDDEN_PREFIXES = (
    "fast_domain.config",
    "fast_domain.assets",
    "fast_domain.egress",
    "fast_domain.info",
    "fast_domain.invoke",
    "fast_domain.arq",
    "fast_domain.files",
    "fast_domain.auth",
    "sqlalchemy",
    "fastapi",
    "starlette",
    "arq",
)

SOURCE_ROOT = Path(ytdlp.__file__).parents[1]
BOUNDARY_MODULES = sorted(
    [*Path(ytdlp.__file__).parent.rglob("*.py"), Path(process_control.__file__)]
)


def _imported_names(source: str, package: str) -> set[str]:
    """Every dotted name `source` imports, including function-local imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                parts = parts[: len(parts) - node.level + 1]
                base = ".".join([*parts, base]) if base else ".".join(parts)
            names.add(base)
            # `from fast_domain import config` imports the submodule.
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def _forbidden(names: set[str]) -> list[str]:
    return sorted(
        name
        for name in names
        if any(
            name == prefix or name.startswith(f"{prefix}.")
            for prefix in FORBIDDEN_PREFIXES
        )
    )


def _package_of(path: Path) -> str:
    parts = path.relative_to(SOURCE_ROOT).with_suffix("").parts
    return ".".join(parts if path.name == "__init__.py" else parts[:-1])


def test_boundary_covers_every_ytdlp_module_and_process_control():
    names = {path.name for path in BOUNDARY_MODULES}

    assert {
        "__init__.py",
        "client.py",
        "errors.py",
        "probe.py",
        "settings.py",
        "video_id.py",
        "process_control.py",
    } <= names


@pytest.mark.parametrize("path", BOUNDARY_MODULES, ids=lambda path: path.name)
def test_module_imports_no_application_dependencies(path):
    names = _imported_names(path.read_text(encoding="utf-8"), _package_of(path))

    assert _forbidden(names) == [], f"{path.name} imports a forbidden module"


def test_scan_flags_forbidden_imports():
    source = (
        "from fast_domain import config\n"
        "import sqlalchemy.orm\n"
        "from . import egress\n"
        "def late():\n"
        "    from fast_domain.egress.proxy import resolve_egress_proxy\n"
    )

    assert {
        "fast_domain.config",
        "fast_domain.egress",
        "fast_domain.egress.proxy",
        "sqlalchemy.orm",
    } <= set(_forbidden(_imported_names(source, "fast_domain")))


@pytest.mark.parametrize("module", ["fast_domain.ytdlp", "fast_domain.process_control"])
def test_import_does_not_load_application_modules(module):
    script = (
        "import sys\n"
        f"import {module}\n"
        "loaded = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name.startswith(\n"
        "        (\n"
        "            'fast_domain.config',\n"
        "            'fast_domain.assets',\n"
        "            'fast_domain.egress',\n"
        "            'fast_domain.info',\n"
        "            'fast_domain.invoke',\n"
        "        )\n"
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
