"""PostgreSQL concurrency coverage for work-row claims."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import String, create_engine, select, text
from sqlalchemy.orm import Mapped, mapped_column, sessionmaker

from fast_domain.repom import BaseModelAuto
from fast_domain.work_claims import (
    ReclaimResult,
    WorkClaim,
    WorkClaimMixin,
    WorkClaimSpec,
    claim_next,
    finish,
    reclaim_expired,
)

POSTGRES_URL = os.getenv("FAST_DOMAIN_TEST_POSTGRES_URL")
pytestmark = [
    pytest.mark.allow_network,
    pytest.mark.skipif(
        not POSTGRES_URL,
        reason="FAST_DOMAIN_TEST_POSTGRES_URL is required for PostgreSQL integration coverage",
    ),
]


class PostgresWorkRow(BaseModelAuto, WorkClaimMixin):
    __tablename__ = "work_claim_postgres_rows"

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    detail: Mapped[str] = mapped_column(String(100), nullable=False, default="")


def _spec():
    return WorkClaimSpec(
        model=PostgresWorkRow,
        status_column=PostgresWorkRow.status,
        claimable=("pending",),
        claimed="processing",
        on_expired="pending",
    )


@pytest.fixture
def postgres_schema():
    schema = "work_claim_" + uuid.uuid4().hex
    admin = create_engine(POSTGRES_URL, connect_args={"connect_timeout": 5})
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        POSTGRES_URL,
        connect_args={
            "connect_timeout": 5,
            "options": f"-csearch_path={schema} -clock_timeout=5000 -cstatement_timeout=10000",
        },
    )
    PostgresWorkRow.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_concurrent_claim_next_hands_out_disjoint_rows(postgres_schema):
    factory = sessionmaker(bind=postgres_schema)
    with factory.begin() as session:
        session.add_all([PostgresWorkRow(status="pending") for _ in range(4)])

    barrier = Barrier(2)

    def claim_batch():
        with factory() as session:
            barrier.wait(timeout=10)
            claims = claim_next(
                session,
                _spec(),
                now=datetime.now(timezone.utc),
                lease=timedelta(minutes=1),
                limit=2,
                order_by=PostgresWorkRow.id,
            )
            row_ids = {claim.row_id for claim in claims}
            session.commit()
            return row_ids

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [
            future.result(timeout=20)
            for future in (executor.submit(claim_batch), executor.submit(claim_batch))
        ]

    assert len(first) == 2
    assert len(second) == 2
    assert first.isdisjoint(second)


def test_finish_racing_reclaim_expired_has_exactly_one_winner(postgres_schema):
    factory = sessionmaker(bind=postgres_schema)
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        row = PostgresWorkRow(
            status="processing",
            claim_token="race-token",
            claimed_at=now - timedelta(minutes=10),
            lease_expires_at=now - timedelta(minutes=1),
            claim_attempts=1,
        )
        session.add(row)
        session.flush()
        claim = WorkClaim(
            row_id=row.id,
            token="race-token",
            claimed_at=row.claimed_at,
            lease_expires_at=row.lease_expires_at,
            attempts=row.claim_attempts,
        )
        session.commit()
    barrier = Barrier(2)

    def finish_claim():
        with factory() as session:
            barrier.wait(timeout=10)
            won = finish(session, _spec(), claim, status="done")
            session.commit()
            return won

    def reclaim_claim():
        with factory() as session:
            barrier.wait(timeout=10)
            reclaimed = reclaim_expired(
                session,
                _spec(),
                now=now,
                limit=1,
            )
            session.commit()
            return reclaimed

    with ThreadPoolExecutor(max_workers=2) as executor:
        finish_future = executor.submit(finish_claim)
        reclaim_future = executor.submit(reclaim_claim)
        outcomes = (finish_future.result(timeout=20), reclaim_future.result(timeout=20))

    finish_won, reclaim_result = outcomes
    assert isinstance(reclaim_result, ReclaimResult)
    assert (
        sum((finish_won, bool(reclaim_result.reclaimed or reclaim_result.exhausted)))
        == 1
    )
    assert reclaim_result in {
        ReclaimResult(reclaimed=(claim.row_id,), exhausted=()),
        ReclaimResult(reclaimed=(), exhausted=()),
    }
    with factory() as session:
        row_status = session.scalar(
            select(PostgresWorkRow.status).where(PostgresWorkRow.id == claim.row_id)
        )
    assert row_status in {"done", "pending"}
