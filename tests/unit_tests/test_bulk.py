from __future__ import annotations

import pytest
from sqlalchemy import Column, MetaData, String, Table, create_engine, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session

from fast_domain.bulk import (
    UNCHANGED,
    BulkResponse,
    run_bulk,
    run_bulk_async,
)
from fast_domain.exceptions import ConflictError, ResourceNotFoundError, ValidationError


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
        ("ok", None),
    ]
    assert all("private details" not in (outcome.message or "") for outcome in outcomes)
    assert outcomes[2].message == "Resource was not found."
    assert outcomes[3].message == "Input validation failed."
    assert outcomes[4].message == "Operation conflicts with existing data or state."
    response = BulkResponse.from_outcomes(outcomes)
    assert response.model_dump() == {
        "outcomes": [outcome.model_dump() for outcome in outcomes],
        "ok": 2,
        "unchanged": 1,
        "errors": 4,
    }


def test_run_bulk_isolates_each_key_and_redacts_errors() -> None:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    values = _values_table(metadata)
    metadata.create_all(engine)

    try:
        with Session(engine) as session:

            def apply(key: str):
                if key == "unchanged":
                    session.execute(insert(values).values(value="rolled-back"))
                    return UNCHANGED
                if key == "missing":
                    raise ResourceNotFoundError("private details: missing")
                if key == "invalid":
                    raise ValidationError("private details: invalid")
                if key == "conflict":
                    raise ConflictError("private details: conflict")
                if key == "duplicate":
                    session.execute(insert(values).values(value="first"))
                    return None
                session.execute(insert(values).values(value=key))
                return None

            outcomes = run_bulk(
                session,
                ["first", "unchanged", "missing", "invalid", "conflict", "duplicate", "last"],
                apply,
            )

            _assert_outcomes(outcomes)
            saved_values = session.scalars(select(values.c.value)).all()
            assert set(saved_values) == {"first", "last"}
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
    if key == "duplicate":
        await session.execute(insert(values).values(value="first"))
        return None
    await session.execute(insert(values).values(value=key))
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
            outcomes = await run_bulk_async(
                session,
                ["first", "unchanged", "missing", "invalid", "conflict", "duplicate", "last"],
                lambda key: _apply_async(session, values, key),
            )

            _assert_outcomes(outcomes)
            result = await session.execute(select(values.c.value))
            assert set(result.scalars().all()) == {"first", "last"}
    finally:
        await engine.dispose()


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
