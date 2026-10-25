"""`fast_domain.process_control` and its re-exports from the invoke runner."""

from __future__ import annotations

import subprocess

import pytest

from fast_domain import process_control
from fast_domain.arq import launcher
from fast_domain.invoke import subprocess_runner

MOVED_NAMES = [
    "ProcessIdentity",
    "capture_process_identity",
    "close_process_identity",
    "get_subprocess_process_group_kwargs",
    "is_windows",
    "kill_process_group",
    "kill_windows_process_tree",
    "send_process_group_signal",
]


@pytest.mark.parametrize("name", MOVED_NAMES)
def test_subprocess_runner_re_exports_the_process_control_helpers(name):
    assert getattr(subprocess_runner, name) is getattr(process_control, name)


@pytest.mark.parametrize(
    "name",
    [
        "get_subprocess_process_group_kwargs",
        "is_windows",
        "kill_process_group",
        "send_process_group_signal",
    ],
)
def test_arq_launcher_still_imports_the_helpers_from_the_runner(name):
    assert getattr(launcher, name) is getattr(process_control, name)


def test_process_group_kwargs_on_windows(monkeypatch):
    monkeypatch.setattr(process_control, "is_windows", lambda: True)

    assert process_control.get_subprocess_process_group_kwargs() == {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    }


def test_process_group_kwargs_on_posix(monkeypatch):
    monkeypatch.setattr(process_control, "is_windows", lambda: False)

    assert process_control.get_subprocess_process_group_kwargs() == {
        "start_new_session": True
    }


def test_capture_process_identity_returns_none_without_a_pid():
    assert process_control.capture_process_identity(object()) is None
    assert process_control.close_process_identity(None) is None
