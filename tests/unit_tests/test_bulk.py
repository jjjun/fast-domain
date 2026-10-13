from __future__ import annotations

import pytest
from pydantic import BaseModel
from sqlalchemy import Column, MetaData, String, Table, create_engine, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session

from fast_domain.bulk import (
    UNCHANGED,
    BulkKeyError,
    BulkOutcome,
    BulkResponse,
    run_bulk,
    run_bulk_async,
)
from fast_domain.exceptions import (
    ConflictError,
    DuplicateResourceError,
    ResourceNotFoundError,
    ValidationError,
)


def _values_table(metadata: MetaData) -> Table:
    return Table(
        "bulk_values",
        metadata,
        Column("value", String, primary_key=True),
    )


def _assert_outcomes(outcomes) -> None:
    assert [(outcome.status, outcome.code) for outcome in outcomes] == [
        ("ok", None),
        ("unchanged", None),
        ("error", "not_found"),
        ("error", "validation_error"),
        ("error", "conflict"),
        ("error", "conflict"),
        ("error", "conflict"),
        ("error", "project_rule"),
        ("ok", None),
    ]
    assert all("private details" not in (outcome.message or "") for outcome in outcomes)
    assert outcomes[2].message == "Resource was not found."
    assert outcomes[3].message == "Input validation failed."
    assert outcomes[4].message == "Operation conflicts with existing data or state."
    assert outcomes[5].message == "Operation conflicts with existing data or state."
    assert outcomes[6].message == "Operation conflicts with existing data or state."
    assert outcomes[7].message == "Use the project-specific resolution."
    assert all(outcome.row is None for outcome in outcomes if outcome.status == "error")
    assert outcomes[0].row == {"key": "first"}
    assert outcomes[1].row == {"key": "unchanged"}
    assert outcomes[8].row is None
    response = BulkResponse.from_outcomes(outcomes)
    assert response.model_dump() == {
        "results": [outcome.model_dump() for outcome in outcomes],
        "ok": 2,
        "unchanged": 1,
        "errors": 6,
    }


def test_run_bulk_isolates_each_key_and_redacts_errors() -> None:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    values = _values_table(metadata)
    metadata.create_all(engine)

    try:
        with Session(engine) as session:
            processed_keys: list[str] = []
            build_rows_calls: list[list[str]] = []

            def apply(key: str):
                processed_keys.append(key)
                return _apply_sync_session(session, values, key)

            def build_rows(keys: list[str]) -> dict[str, dict[str, str]]:
                build_rows_calls.append(keys)
                return {key: {"key": key} for key in ("first", "unchanged") if key in keys}

            outcomes = run_bulk(
                session,
                [
                    "first",
                    "unchanged",
                    "first",
                    "missing",
                    "invalid",
                    "conflict",
                    "duplicate_resource",
                    "duplicate",
                    "project_error",
                    "last",
                ],
                apply,
                build_rows=build_rows,
            )

            _assert_outcomes(outcomes)
            assert processed_keys == [
                "first",
                "unchanged",
                "missing",
                "invalid",
                "conflict",
                "duplicate_resource",
                "duplicate",
                "project_error",
                "last",
            ]
            assert build_rows_calls == [["first", "unchanged", "last"]]
            saved_values = session.scalars(select(values.c.value)).all()
            assert set(saved_values) == {"first", "rolled-back", "last"}
    finally:
        engine.dispose()


async def _apply_async(session: AsyncSession, values: Table, key: str):
    if key == "unchanged":
        await session.execute(insert(values).values(value="rolled-back"))
        return UNCHANGED
    if key == "missing":
        raise ResourceNotFoundError("private details: missing")
    if key == "invalid":
        raise ValidationError("private details: invalid")
    if key == "conflict":
        raise ConflictError("private details: conflict")
    if key == "duplicate_resource":
        raise DuplicateResourceError("private details: duplicate")
    if key == "duplicate":
        await session.execute(insert(values).values(value="first"))
        return None
    if key == "project_error":
        raise BulkKeyError("project_rule", "Use the project-specific resolution.")
    await session.execute(insert(values).values(value=key))
    return None


def _apply_sync_session(session: Session, values: Table, key: str):
    if key == "unchanged":
        session.execute(insert(values).values(value="rolled-back"))
        return UNCHANGED
    if key == "missing":
        raise ResourceNotFoundError("private details: missing")
    if key == "invalid":
        raise ValidationError("private details: invalid")
    if key == "conflict":
        raise ConflictError("private details: conflict")
    if key == "duplicate_resource":
        raise DuplicateResourceError("private details: duplicate")
    if key == "duplicate":
        session.execute(insert(values).values(value="first"))
        return None
    if key == "project_error":
        raise BulkKeyError("project_rule", "Use the project-specific resolution.")
    session.execute(insert(values).values(value=key))
    return None


@pytest.mark.asyncio
async def test_run_bulk_async_matches_sync_savepoint_outcomes() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    metadata = MetaData()
    values = _values_table(metadata)

    try:
        async with engine.begin() as connection:
            await connection.run_sync(metadata.create_all)
        async with AsyncSession(engine) as session:
            processed_keys: list[str] = []
            build_rows_calls: list[list[str]] = []

            async def apply(key: str):
                processed_keys.append(key)
                return await _apply_async(session, values, key)

            def build_rows(keys: list[str]) -> dict[str, dict[str, str]]:
                build_rows_calls.append(keys)
                return {key: {"key": key} for key in ("first", "unchanged") if key in keys}

            outcomes = await run_bulk_async(
                session,
                [
                    "first",
                    "unchanged",
                    "first",
                    "missing",
                    "invalid",
                    "conflict",
                    "duplicate_resource",
                    "duplicate",
                    "project_error",
                    "last",
                ],
                apply,
                build_rows=build_rows,
            )

            _assert_outcomes(outcomes)
            assert processed_keys == [
                "first",
                "unchanged",
                "missing",
                "invalid",
                "conflict",
                "duplicate_resource",
                "duplicate",
                "project_error",
                "last",
            ]
            assert build_rows_calls == [["first", "unchanged", "last"]]
            result = await session.execute(select(values.c.value))
            assert set(result.scalars().all()) == {"first", "rolled-back", "last"}
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_bulk_async_accepts_sync_session() -> None:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    values = _values_table(metadata)
    metadata.create_all(engine)

    try:
        with Session(engine) as session:
            processed_keys: list[str] = []
            build_rows_calls: list[list[str]] = []

            async def apply(key: str):
                processed_keys.append(key)
                return _apply_sync_session(session, values, key)

            def build_rows(keys: list[str]) -> dict[str, dict[str, str]]:
                build_rows_calls.append(keys)
                return {
                    key: {"key": key} for key in ("first", "unchanged") if key in keys
                }

            outcomes = await run_bulk_async(
                session,
                [
                    "first",
                    "unchanged",
                    "first",
                    "missing",
                    "invalid",
                    "conflict",
                    "duplicate_resource",
                    "duplicate",
                    "project_error",
                    "last",
                ],
                apply,
                build_rows=build_rows,
            )

            _assert_outcomes(outcomes)
            assert processed_keys == [
                "first",
                "unchanged",
                "missing",
                "invalid",
                "conflict",
                "duplicate_resource",
                "duplicate",
                "project_error",
                "last",
            ]
            assert build_rows_calls == [["first", "unchanged", "last"]]
            saved_values = session.scalars(select(values.c.value)).all()
            assert set(saved_values) == {"first", "rolled-back", "last"}
    finally:
        engine.dispose()


def test_run_bulk_rejects_too_many_keys_before_work() -> None:
    called: list[str] = []

    with pytest.raises(ValidationError, match="at most 1 keys"):
        run_bulk(None, ["one", "two"], called.append, max_keys=1)

    assert called == []


@pytest.mark.asyncio
async def test_run_bulk_async_rejects_too_many_keys_before_work() -> None:
    called: list[str] = []

    async def apply(key: str) -> None:
        called.append(key)

    with pytest.raises(ValidationError, match="at most 1 keys"):
        await run_bulk_async(None, ["one", "two"], apply, max_keys=1)

    assert called == []


def test_bulk_key_error_without_message_keeps_code_and_null_message() -> None:
    error = BulkKeyError("invalid_state")
    assert error.code == "invalid_state"
    assert error.message is None
    assert str(error) == "invalid_state"

    engine = create_engine("sqlite://")
    try:
        with Session(engine) as session:

            def apply(key: str):
                raise error

            (outcome,) = run_bulk(session, ["k"], apply)
            assert outcome.model_dump() == {
                "key": "k",
                "status": "error",
                "code": "invalid_state",
                "message": None,
                "row": None,
            }
    finally:
        engine.dispose()


def test_bulk_response_supports_typed_rows_and_single_parameter_compatibility() -> None:
    class SomeModel(BaseModel):
        value: str

    outcome = BulkOutcome[str](key="one", status="ok")
    response = BulkResponse[str](results=[outcome], ok=1, unchanged=0, errors=0)
    assert response.results[0].row is None

    schema = BulkResponse[int, SomeModel].model_json_schema()
    outcome_ref = schema["properties"]["results"]["items"]["$ref"]
    outcome_schema = schema["$defs"][outcome_ref.rsplit("/", maxsplit=1)[-1]]
    row_schema = outcome_schema["properties"]["row"]
    assert {"$ref": "#/$defs/SomeModel"} in row_schema["anyOf"]
