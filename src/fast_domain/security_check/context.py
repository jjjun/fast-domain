"""Types shared by production security checks."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class SecurityCheckResult:
    label: str
    status: str
    detail: str = ""


@dataclass(frozen=True)
class SecurityCheckContext:
    exec_env: str | None
    is_prod: bool
    root_path: Path


SecurityCheck = Callable[[SecurityCheckContext], list[SecurityCheckResult]]


def pass_result(label: str, detail: str = "") -> SecurityCheckResult:
    return SecurityCheckResult(label, "PASS", detail)


def fail_result(label: str, detail: str = "") -> SecurityCheckResult:
    return SecurityCheckResult(label, "FAIL", detail)


def warn_result(label: str, detail: str = "") -> SecurityCheckResult:
    return SecurityCheckResult(label, "WARN", detail)
