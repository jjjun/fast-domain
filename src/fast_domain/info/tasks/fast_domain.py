"""Runtime info invoke tasks."""

from __future__ import annotations

import platform
import shutil
import subprocess
from importlib import resources
from pathlib import Path

from fast_domain.egress.subprocess_env import build_subprocess_env
from fast_domain.info.cli import display_info
from fast_domain.invoke import task


@task
def info(c):
    """Display fast-domain runtime information."""
    display_info()


def _find_powershell_executable() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell.exe") or shutil.which("powershell")


def _installer_script_path() -> Path:
    script = resources.files("fast_domain.scripts.powershell").joinpath("install-profile.ps1")
    return Path(str(script))


@task(name="win-setup")
def win_setup(c, project_root: str | None = None, profile_path: str | None = None):
    """Install the fast-domain PowerShell task helper into the user profile."""
    if platform.system() != "Windows":
        print("fast-domain.win-setup is only supported on Windows PowerShell environments.")
        return {
            "installed": False,
            "reason": "unsupported-platform",
        }

    powershell = _find_powershell_executable()
    if not powershell:
        raise RuntimeError("PowerShell executable not found.")

    root = Path(project_root).resolve() if project_root else Path.cwd().resolve()
    installer = _installer_script_path()

    command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(installer),
        "-ProjectRoot",
        str(root),
        "-EnableMenuComplete",
    ]
    if profile_path:
        command.extend(["-ProfilePath", profile_path])

    completed = subprocess.run(
        command,
        check=False,
        text=True,
        capture_output=True,
        env=build_subprocess_env(),
    )

    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, end="")

    if completed.returncode != 0:
        raise RuntimeError(f"PowerShell profile installation failed: exit {completed.returncode}")

    return {
        "installed": True,
        "project_root": str(root),
        "installer": str(installer),
    }
