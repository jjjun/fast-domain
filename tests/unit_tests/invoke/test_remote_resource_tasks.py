"""Exercise operator commands through Invoke's real command-line parser."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from invoke import Collection, Program

from fast_domain.invoke.tasks import tasks


@pytest.mark.parametrize("confirmed", [False, True])
def test_recovery_confirmation_is_an_explicit_boolean_flag(monkeypatch, capsys, confirmed):
    session = object()
    monkeypatch.setattr(tasks, "get_reusable_sync_transaction", lambda: nullcontext(session))
    service = MagicMock()
    service.recover.return_value = True
    factory = MagicMock(return_value=service)
    monkeypatch.setattr(tasks, "RemoteResourceOwnershipService", factory)
    program = Program(namespace=Collection(tasks.recover_remote_resource))
    argv = [
        "invoke", "recover-remote-resource", "--resource-key", "browser-profile",
        "--expected-token", "ownership-token", "--actor", "operator",
        "--reason", "worker stopped", "--evidence", "remote stop verified",
    ]
    if confirmed:
        argv.append("--confirmed-stopped")

    program.run(argv, exit=False)

    factory.assert_called_once_with(session)
    service.recover.assert_called_once_with(
        resource_key="browser-profile", expected_token="ownership-token",
        actor="operator", reason="worker stopped", evidence="remote stop verified",
        confirmed_stopped=confirmed,
    )
    assert json.loads(capsys.readouterr().out) == {
        "resource_key": "browser-profile", "recovered": True,
    }


@pytest.mark.parametrize("found", [False, True])
def test_inspection_prints_ownership_json(monkeypatch, capsys, found):
    session = MagicMock()
    fields = dict(
        resource_key="browser-profile", status="quarantined", token="ownership-token",
        host_id="worker-host", task_log_id=42, quarantine_reason="remote stop unknown",
    )
    service = MagicMock()
    service.get_ownership.return_value = SimpleNamespace(**fields) if found else None
    factory = MagicMock(return_value=service)
    monkeypatch.setattr(tasks, "RemoteResourceOwnershipService", factory)
    monkeypatch.setattr(tasks, "get_reusable_sync_transaction", lambda: nullcontext(session))
    program = Program(namespace=Collection(tasks.inspect_remote_resource))

    program.run(["invoke", "inspect-remote-resource", "--resource-key", "browser-profile"], exit=False)

    factory.assert_called_once_with(session)
    service.get_ownership.assert_called_once_with("browser-profile")

    expected = {**fields, "found": True} if found else {
        "resource_key": "browser-profile", "found": False,
    }
    assert json.loads(capsys.readouterr().out) == expected


def test_remote_resource_listing_json_never_prints_tokens(monkeypatch, capsys):
    session = MagicMock()
    service = MagicMock()
    service.list_active.return_value = [
        {"resource_key": "browser-profile", "status": "held", "token": "secret"}
    ]
    factory = MagicMock(return_value=service)
    monkeypatch.setattr(tasks, "RemoteResourceOwnershipService", factory)
    monkeypatch.setattr(tasks, "get_reusable_sync_transaction", lambda: nullcontext(session))
    program = Program(namespace=Collection(tasks.list_remote_resources))

    program.run(["invoke", "list-remote-resources", "--json"])

    factory.assert_called_once_with(session)
    service.list_active.assert_called_once_with()
    output = capsys.readouterr().out
    assert "secret" not in output
    assert "token" not in output
    assert json.loads(output) == {
        "count": 1,
        "items": [{"resource_key": "browser-profile", "status": "held"}],
    }
