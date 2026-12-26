from types import SimpleNamespace

from fast_domain.cli.formatting import (
    format_diagnostic_line,
    format_diagnostic_lines,
    format_level,
    should_use_color,
)
from fast_domain.invoke.io_capture import _CaptureProxy, capture_io


class _Stream:
    def __init__(self, is_tty: bool):
        self._is_tty = is_tty

    def isatty(self):
        return self._is_tty


def test_should_use_color_respects_explicit_flag(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert should_use_color(_Stream(False), color=True) is True
    assert should_use_color(_Stream(True), color=False) is False


def test_should_use_color_respects_force_color(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert should_use_color(_Stream(False)) is True


def test_should_use_color_respects_clicolor_force(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setenv("CLICOLOR_FORCE", "true")

    assert should_use_color(_Stream(False)) is True


def test_should_use_color_ignores_falsey_force_color(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "0")

    assert should_use_color(_Stream(False)) is False


def test_should_use_color_force_color_precedes_no_color(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert should_use_color(_Stream(False)) is True


def test_should_use_color_respects_no_color(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("CLICOLOR_FORCE", raising=False)

    assert should_use_color(_Stream(True)) is False


def test_should_use_color_uses_tty(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("CLICOLOR_FORCE", raising=False)

    assert should_use_color(_Stream(True)) is True
    assert should_use_color(_Stream(False)) is False


def test_should_use_color_uses_capture_proxy_original_tty(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("CLICOLOR_FORCE", raising=False)

    stream = _CaptureProxy("stdout", _Stream(True))

    assert should_use_color(stream) is True
    with capture_io(tee=True):
        assert should_use_color(stream) is True
    with capture_io(tee=False):
        assert should_use_color(stream) is False


def test_format_level_colors_known_levels():
    assert format_level("ok", color=False) == "[ok]"
    assert format_level("ok", color=True) == "\033[32m[ok]\033[0m"
    assert format_level("custom", color=True) == "[custom]"


def test_format_diagnostic_lines_color_only_level():
    diagnostics = [
        SimpleNamespace(level="warn", name="secret_key", message="not configured"),
    ]

    lines = format_diagnostic_lines(diagnostics, color=True)

    assert lines == ["\033[33m[warn]\033[0m secret_key: not configured"]


def test_format_diagnostic_line_without_color():
    assert (
        format_diagnostic_line("hint", "generate", "run command", color=False)
        == "[hint] generate: run command"
    )
