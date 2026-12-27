"""``fast_domain.invoke.health`` keeps resolving the task log triage names.

The triage functions are defined in ``fast_domain.invoke.triage``, which
imports the health module. See the "Task Log Triage" section of
``docs/guides/invoke/README.md``.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from fast_domain.invoke import health, triage

_TRIAGE_NAMES = (
    "DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN",
    "DEFAULT_STUCK_THRESHOLD_MINUTES",
    "MESSAGE_HEAD_CHARS",
    "build_task_log_triage",
    "cron_minute_slots",
    "expected_cron_firings",
    "format_task_log_triage",
    "get_task_log_triage_payload",
    "min_cron_interval",
)


def _run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )


def test_triage_module_exports_the_names_that_health_resolves():
    assert sorted(triage.__all__) == sorted(_TRIAGE_NAMES)
    assert sorted(health._TRIAGE_EXPORTS) == sorted(_TRIAGE_NAMES)


@pytest.mark.parametrize("name", _TRIAGE_NAMES)
def test_health_resolves_a_triage_name_to_the_object_of_the_triage_module(name):
    assert getattr(health, name) is getattr(triage, name)


def test_health_lists_the_triage_names():
    assert set(_TRIAGE_NAMES) <= set(dir(health))


def test_health_has_no_attribute_for_another_name():
    with pytest.raises(AttributeError) as exc_info:
        health.no_such_name  # noqa: B018

    assert str(exc_info.value) == (
        "module 'fast_domain.invoke.health' has no attribute 'no_such_name'"
    )


@pytest.mark.parametrize(
    ("first_import", "triage_loaded_by_it"),
    [
        ("fast_domain.invoke.health", False),
        ("fast_domain.invoke.triage", True),
    ],
)
def test_triage_names_import_from_health_whichever_module_loads_first(
    first_import, triage_loaded_by_it
):
    script = (
        "import sys\n"
        f"import {first_import}\n"
        # Importing the health module alone does not load the triage module.
        f"assert ('fast_domain.invoke.triage' in sys.modules) is {triage_loaded_by_it}\n"
        "from fast_domain.invoke.health import (\n"
        "    build_task_log_triage,\n"
        "    get_task_log_triage_payload,\n"
        ")\n"
        "from fast_domain.invoke import triage\n"
        "assert get_task_log_triage_payload is triage.get_task_log_triage_payload\n"
        "assert build_task_log_triage is triage.build_task_log_triage\n"
    )

    result = _run(script)

    assert result.returncode == 0, result.stderr
