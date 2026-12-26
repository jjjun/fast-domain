"""Small terminal formatting helpers for invoke and CLI output."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import TextIO

RESET = "\033[0m"
LEVEL_COLORS = {
    "ok": "\033[32m",
    "warn": "\033[33m",
    "fail": "\033[31m",
    "hint": "\033[36m",
}


# One result line of a doctor command (``auth.doctor``, ``ai.doctor``).
@dataclass(frozen=True)
class Diagnostic:
    level: str
    name: str
    message: str


def should_use_color(stream: TextIO | None = None, *, color: bool | None = None) -> bool:
    if color is not None:
        return color
    if _truthy_env("FORCE_COLOR") or _truthy_env("CLICOLOR_FORCE"):
        return True
    if os.getenv("NO_COLOR") is not None:
        return False

    target = stream or sys.stdout
    isatty = getattr(target, "isatty", None)
    return bool(isatty and isatty())


def colorize(text: str, color_code: str, *, enabled: bool) -> str:
    if not enabled or not color_code:
        return text
    return f"{color_code}{text}{RESET}"


def format_level(level: str, *, color: bool = False) -> str:
    label = f"[{level}]"
    return colorize(label, LEVEL_COLORS.get(level, ""), enabled=color)


def format_diagnostic_line(
    level: str,
    name: str,
    message: str,
    *,
    color: bool = False,
) -> str:
    return f"{format_level(level, color=color)} {name}: {message}"


def format_diagnostic_lines(
    diagnostics: list[Diagnostic],
    *,
    color: bool = False,
) -> list[str]:
    return [
        format_diagnostic_line(
            item.level,
            item.name,
            item.message,
            color=color,
        )
        for item in diagnostics
    ]


def _truthy_env(name: str) -> bool:
    value = os.getenv(name)
    if value is None:
        return False
    return value.strip().lower() not in {"", "0", "false", "no", "off"}
