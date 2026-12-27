"""How the create and update decorators answer an ``IntegrityError``.

Every case runs for both decorators, for sync and async endpoints, for an
error raised while saving and one raised by the commit, and for a session
passed by the endpoint and the decorator's own transaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from fast_domain.endpoints import create_endpoint, update_endpoint
from tests.unit_tests.endpoints._helpers import TaskCreate, TaskUpdate

_TITLE_ONLY = ["title"]


def _unique_violation() -> IntegrityError:
    return IntegrityError(
        "INSERT INTO tasks", {}, Exception("UNIQUE constraint failed: tasks.title")
    )


def _other_violation() -> IntegrityError:
    return IntegrityError(
        "INSERT INTO tasks", {}, Exception("NOT NULL constraint failed: tasks.title")
    )


class _RecordingModel:
    """Stand-in for ``repository.model`` that records when its name is read.

    The detail text of the 400 response is the only thing that reads the name
    in these cases, so the record shows when the detail was built.
    """

    def __init__(self, events: list[str]) -> None:
        self._events = events

    @property
    def __name__(self) -> str:
        self._events.append("detail")
        return "Task"


class _OwnTransaction:
    """Stand-in for the transaction the decorators open when no session is passed."""

    def __init__(self, session: Any, commit_error: Exception | None) -> None:
        self._session = session
        self._commit_error = commit_error

    def _leave(self, exc: BaseException | None) -> bool:
        if exc is None and self._commit_error is not None:
            raise self._commit_error
        return False

    def __enter__(self) -> Any:
        return self._session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return self._leave(exc)

    async def __aenter__(self) -> Any:
        return self._session

    async def __aexit__(self, exc_type, exc, traceback) -> bool:
        return self._leave(exc)


@dataclass
class _Case:
    decorator: str
    is_async: bool
    stage: str
    own_transaction: bool
    events: list[str] = field(default_factory=list)

    async def call(
        self,
        monkeypatch: pytest.MonkeyPatch,
        error: IntegrityError,
        *,
        unique_fields: list[str] | None = _TITLE_ONLY,
        rollback_error: Exception | None = None,
    ) -> Any:
        """Call a decorated endpoint whose save or commit raises ``error``."""
        repository = Mock()
        repository.model = _RecordingModel(self.events)
        session = AsyncMock() if self.is_async else Mock()

        def rollback() -> None:
            self.events.append("rollback")
            if rollback_error is not None:
                raise rollback_error

        session.rollback.side_effect = rollback
        write_name = "dict_save" if self.decorator == "create" else "save"
        if self.is_async:
            repository.get_by = AsyncMock(return_value=Mock())
            setattr(repository, write_name, AsyncMock(return_value=Mock()))
        if self.stage == "save":
            getattr(repository, write_name).side_effect = error
        elif not self.own_transaction:
            session.commit.side_effect = error

        transaction = _OwnTransaction(
            session, error if self.stage == "commit" else None
        )
        for name in ("get_reusable_sync_transaction", "get_reusable_async_transaction"):
            monkeypatch.setattr(
                f"fast_domain.endpoints.base.{name}", lambda: transaction
            )
        monkeypatch.setattr(
            "fast_domain.endpoints.update.update_model_fields",
            lambda *args, **kwargs: None,
        )

        endpoint, kwargs = self._endpoint(Mock(return_value=repository), unique_fields)
        if not self.own_transaction:
            kwargs["session"] = session
        result = endpoint(**kwargs)
        return await result if self.is_async else result

    def _endpoint(self, repository_class: Mock, unique_fields: list[str] | None):
        if self.decorator == "create":
            decorate = create_endpoint(repository_class, unique_fields=unique_fields)
            kwargs: dict[str, Any] = {"payload": TaskCreate(title="Taken")}
            if self.is_async:

                @decorate
                async def create_task(payload: TaskCreate, session=None):
                    pass

                return create_task, kwargs

            @decorate
            def create_task_sync(payload: TaskCreate, session=None):
                pass

            return create_task_sync, kwargs

        decorate = update_endpoint(repository_class, unique_fields=unique_fields)
        kwargs = {"task_id": 1, "payload": TaskUpdate(title="Taken")}
        if self.is_async:

            @decorate
            async def update_task(task_id: int, payload: TaskUpdate, session=None):
                pass

            return update_task, kwargs

        @decorate
        def update_task_sync(task_id: int, payload: TaskUpdate, session=None):
            pass

        return update_task_sync, kwargs


@pytest.fixture(
    params=[
        (decorator, is_async, stage, own_transaction)
        for decorator in ("create", "update")
        for is_async in (False, True)
        for stage in ("save", "commit")
        for own_transaction in (False, True)
    ],
    ids=lambda param: "-".join(
        (
            param[0],
            "async" if param[1] else "sync",
            param[2],
            "own_transaction" if param[3] else "passed_session",
        )
    ),
)
def case(request) -> _Case:
    return _Case(*request.param)


@pytest.mark.parametrize(
    ("unique_fields", "detail"),
    [
        pytest.param(["title"], "Task with this title already exists", id="one-field"),
        pytest.param(
            ["title", "key"],
            "Task with this title already exists",
            id="first-of-two-fields",
        ),
        pytest.param(None, "Duplicate task detected", id="no-fields"),
        pytest.param([], "Duplicate task detected", id="empty-fields"),
    ],
)
async def test_unique_violation_rolls_back_then_raises_bad_request(
    case, monkeypatch, unique_fields, detail
):
    error = _unique_violation()

    with pytest.raises(HTTPException) as exc_info:
        await case.call(monkeypatch, error, unique_fields=unique_fields)

    assert type(exc_info.value) is HTTPException
    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == detail
    assert exc_info.value.__cause__ is error
    # One rollback on the session in use, before the detail text is built.
    assert case.events == ["rollback", "detail"]


async def test_other_integrity_error_propagates_without_rollback(case, monkeypatch):
    error = _other_violation()

    with pytest.raises(IntegrityError) as exc_info:
        await case.call(monkeypatch, error)

    assert exc_info.value is error
    # How it works today, not a requirement: the session is not rolled back here.
    assert case.events == []


async def test_failing_rollback_propagates_instead_of_bad_request(case, monkeypatch):
    # Records what happens today when the rollback itself fails; nothing
    # documents it as a contract.
    error = _unique_violation()
    rollback_error = RuntimeError("rollback failed")

    with pytest.raises(RuntimeError) as exc_info:
        await case.call(monkeypatch, error, rollback_error=rollback_error)

    assert exc_info.value is rollback_error
    assert exc_info.value.__context__ is error
    assert case.events == ["rollback"]
