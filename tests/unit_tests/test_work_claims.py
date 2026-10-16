"""Unit coverage for synchronous SQLAlchemy work claims."""

from datetime import datetime, timedelta, timezone

import pytest
from repom.custom_types import UTCDateTime
from sqlalchemy import String, create_engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from fast_domain.repom import BaseModelAuto
from fast_domain.work_claims import (
    NO_COLUMN,
    ReclaimResult,
    WorkClaimMixin,
    WorkClaimSpec,
    advance,
    claim_next,
    finish,
    reclaim_expired,
    release,
    renew,
    try_claim,
)


class MixinWorkRow(BaseModelAuto, WorkClaimMixin):
    __tablename__ = "work_claim_mixin_rows"

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    detail: Mapped[str] = mapped_column(String(100), nullable=False, default="")


class PVWorkRow(BaseModelAuto):
    __tablename__ = "work_claim_pv_rows"

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )


class AgentWorkRow(BaseModelAuto):
    __tablename__ = "work_claim_agent_rows"

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    claim_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    target_worker: Mapped[str] = mapped_column(String(50), nullable=False)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    for model in (MixinWorkRow, PVWorkRow, AgentWorkRow):
        model.__table__.create(engine)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


@pytest.fixture
def mixin_spec():
    return WorkClaimSpec(
        model=MixinWorkRow,
        status_column=MixinWorkRow.status,
        claimable=("pending",),
        claimed="processing",
        on_expired="pending",
        max_attempts=3,
        exhausted="error",
    )


@pytest.fixture
def pv_spec():
    return WorkClaimSpec(
        model=PVWorkRow,
        status_column=PVWorkRow.status,
        claimable=("pending",),
        claimed="processing",
        on_expired="failed",
        token_column=PVWorkRow.owner_token,
        claimed_at_column=NO_COLUMN,
        lease_expires_column=PVWorkRow.lease_expires_at,
        attempts_column=NO_COLUMN,
    )


@pytest.fixture
def agent_spec():
    return WorkClaimSpec(
        model=AgentWorkRow,
        status_column=AgentWorkRow.status,
        claimable=("pending",),
        claimed="processing",
        on_expired="pending",
        lease_expires_column=NO_COLUMN,
        attempts_column=NO_COLUMN,
        owned=("processing", "running"),
    )


def test_try_claim_sets_mixin_fields_and_does_not_commit(db_session, mixin_spec):
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=30)
    )

    assert claim is not None
    assert claim.row_id == row.id
    assert claim.token and len(claim.token) == 64
    assert claim.claimed_at == now
    assert claim.lease_expires_at == now + timedelta(seconds=30)
    assert claim.attempts == 1
    assert db_session.in_transaction()
    persisted = db_session.execute(
        select(
            MixinWorkRow.status,
            MixinWorkRow.claim_token,
            MixinWorkRow.claimed_at,
            MixinWorkRow.lease_expires_at,
            MixinWorkRow.claim_attempts,
        ).where(MixinWorkRow.id == row.id)
    ).one()
    assert persisted == (
        "processing",
        claim.token,
        now,
        now + timedelta(seconds=30),
        1,
    )


def test_try_claim_reclaims_an_expired_claim(db_session, mixin_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = MixinWorkRow(
        status="processing",
        claim_token="old-token",
        claimed_at=now - timedelta(minutes=1),
        lease_expires_at=now - timedelta(seconds=1),
        claim_attempts=1,
    )
    db_session.add(row)
    db_session.flush()

    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=30)
    )

    assert claim is not None
    assert claim.token != "old-token"
    assert claim.attempts == 2


def test_claim_next_applies_routing_order_and_limit(db_session, agent_spec):
    db_session.add_all(
        [
            AgentWorkRow(status="pending", target_worker="b"),
            AgentWorkRow(status="pending", target_worker="a"),
            AgentWorkRow(status="pending", target_worker="a"),
        ]
    )
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    claims = claim_next(
        db_session,
        agent_spec,
        now=now,
        lease=None,
        limit=1,
        where=AgentWorkRow.target_worker == "a",
        order_by=AgentWorkRow.id,
        stale_after=timedelta(minutes=5),
    )

    assert len(claims) == 1
    claimed_row = db_session.get(AgentWorkRow, claims[0].row_id)
    assert claimed_row.target_worker == "a"
    assert claimed_row.status == "processing"
    assert claims[0].lease_expires_at is None
    assert claims[0].attempts is None


def test_pv_expired_claim_is_reclaimed_without_takeover(db_session, pv_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = PVWorkRow(
        status="processing",
        owner_token="old-owner",
        lease_expires_at=now - timedelta(seconds=1),
    )
    db_session.add(row)
    db_session.flush()

    assert (
        try_claim(db_session, pv_spec, row.id, now=now, lease=timedelta(seconds=20))
        is None
    )
    assert (
        claim_next(
            db_session,
            pv_spec,
            now=now,
            lease=timedelta(seconds=20),
            limit=1,
        )
        == []
    )
    result = reclaim_expired(db_session, pv_spec, now=now, limit=1)

    assert result == ReclaimResult(reclaimed=(row.id,), exhausted=())
    assert (
        db_session.scalar(select(PVWorkRow.status).where(PVWorkRow.id == row.id))
        == "failed"
    )


def test_pv_style_claim_renews_finishes_and_releases(db_session, pv_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        PVWorkRow(status="pending"),
        PVWorkRow(status="pending"),
        PVWorkRow(status="pending"),
        PVWorkRow(
            status="processing",
            owner_token="expired-token",
            lease_expires_at=now - timedelta(seconds=1),
        ),
    ]
    db_session.add_all(rows)
    db_session.flush()
    first = try_claim(
        db_session, pv_spec, rows[0].id, now=now, lease=timedelta(seconds=10)
    )
    second = try_claim(
        db_session, pv_spec, rows[1].id, now=now, lease=timedelta(seconds=10)
    )
    assert first is not None and second is not None
    next_claims = claim_next(
        db_session,
        pv_spec,
        now=now,
        lease=timedelta(seconds=10),
        limit=1,
        where=PVWorkRow.id == rows[2].id,
    )
    assert [claim.row_id for claim in next_claims] == [rows[2].id]

    assert renew(
        db_session,
        pv_spec,
        first,
        now=now + timedelta(seconds=1),
        lease=timedelta(seconds=30),
    )
    assert finish(db_session, pv_spec, first, status="done")
    assert release(db_session, pv_spec, second, status="pending")
    assert release(db_session, pv_spec, next_claims[0], status="pending")
    assert reclaim_expired(db_session, pv_spec, now=now, limit=5) == ReclaimResult(
        reclaimed=(rows[3].id,), exhausted=()
    )
    assert (
        db_session.scalar(select(PVWorkRow.status).where(PVWorkRow.id == rows[0].id))
        == "done"
    )
    assert (
        db_session.scalar(select(PVWorkRow.status).where(PVWorkRow.id == rows[1].id))
        == "pending"
    )
    assert (
        db_session.scalar(select(PVWorkRow.status).where(PVWorkRow.id == rows[3].id))
        == "failed"
    )


def test_renew_and_finish_are_fenced_and_write_values(db_session, mixin_spec):
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=10)
    )
    assert claim is not None

    assert renew(
        db_session,
        mixin_spec,
        claim,
        now=now + timedelta(seconds=1),
        lease=timedelta(seconds=30),
    )
    assert finish(
        db_session,
        mixin_spec,
        claim,
        status="done",
        values={"detail": "finished"},
    )
    assert not renew(
        db_session,
        mixin_spec,
        claim,
        now=now + timedelta(seconds=2),
        lease=timedelta(seconds=30),
    )
    assert not finish(db_session, mixin_spec, claim, status="done")
    persisted = db_session.execute(
        select(
            MixinWorkRow.status,
            MixinWorkRow.detail,
            MixinWorkRow.claim_token,
            MixinWorkRow.lease_expires_at,
        ).where(MixinWorkRow.id == row.id)
    ).one()
    assert persisted == ("done", "finished", None, None)


def test_release_returns_claim_to_claimable_state(db_session, mixin_spec):
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.flush()
    claim = try_claim(
        db_session,
        mixin_spec,
        row.id,
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        lease=timedelta(seconds=10),
    )
    assert claim is not None

    assert release(
        db_session,
        mixin_spec,
        claim,
        status="pending",
        values={MixinWorkRow.detail: "released"},
    )
    assert not release(db_session, mixin_spec, claim, status="pending")
    assert (
        db_session.scalar(select(MixinWorkRow.status).where(MixinWorkRow.id == row.id))
        == "pending"
    )
    assert (
        db_session.scalar(select(MixinWorkRow.detail).where(MixinWorkRow.id == row.id))
        == "released"
    )


def test_release_can_refund_a_claim_attempt(db_session, mixin_spec, agent_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.flush()
    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=10)
    )
    assert claim is not None and claim.attempts == 1

    assert release(
        db_session,
        mixin_spec,
        claim,
        status="pending",
        refund_attempt=True,
    )
    assert (
        db_session.scalar(
            select(MixinWorkRow.claim_attempts).where(MixinWorkRow.id == row.id)
        )
        == 0
    )

    agent_row = AgentWorkRow(status="pending", target_worker="worker-a")
    db_session.add(agent_row)
    db_session.flush()
    agent_claim = try_claim(
        db_session,
        agent_spec,
        agent_row.id,
        now=now,
        lease=None,
        stale_after=timedelta(minutes=5),
    )
    assert agent_claim is not None
    with pytest.raises(ValueError, match="requires an attempts_column"):
        release(
            db_session,
            agent_spec,
            agent_claim,
            status="pending",
            refund_attempt=True,
        )


def test_claim_helpers_write_consumer_values(db_session, mixin_spec):
    rows = [MixinWorkRow(status="pending"), MixinWorkRow(status="pending")]
    db_session.add_all(rows)
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    first_claim = try_claim(
        db_session,
        mixin_spec,
        rows[0].id,
        now=now,
        lease=timedelta(seconds=10),
        values={"detail": "starting"},
    )
    next_claims = claim_next(
        db_session,
        mixin_spec,
        now=now,
        lease=timedelta(seconds=10),
        where=MixinWorkRow.id == rows[1].id,
        values={MixinWorkRow.detail: "batch"},
    )

    assert first_claim is not None
    assert [claim.row_id for claim in next_claims] == [rows[1].id]
    assert db_session.execute(
        select(MixinWorkRow.status, MixinWorkRow.detail).order_by(MixinWorkRow.id)
    ).all() == [("processing", "starting"), ("processing", "batch")]


def test_claim_value_mappings_reject_managed_columns(db_session, mixin_spec):
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=10)
    )
    assert claim is not None

    operations = (
        lambda values: try_claim(
            db_session,
            mixin_spec,
            row.id,
            now=now,
            lease=timedelta(seconds=10),
            values=values,
        ),
        lambda values: claim_next(
            db_session, mixin_spec, now=now, lease=timedelta(seconds=10), values=values
        ),
        lambda values: finish(
            db_session, mixin_spec, claim, status="done", values=values
        ),
        lambda values: release(
            db_session, mixin_spec, claim, status="pending", values=values
        ),
        lambda values: advance(
            db_session, mixin_spec, claim, status="processing", values=values
        ),
        lambda values: reclaim_expired(
            db_session, mixin_spec, now=now, limit=1, values=values
        ),
        lambda values: reclaim_expired(
            db_session, mixin_spec, now=now, limit=1, exhausted_values=values
        ),
    )
    managed_columns = (
        ("status", MixinWorkRow.status),
        ("claim_token", MixinWorkRow.claim_token),
        ("claimed_at", MixinWorkRow.claimed_at),
        ("lease_expires_at", MixinWorkRow.lease_expires_at),
        ("claim_attempts", MixinWorkRow.claim_attempts),
    )
    for name, attribute in managed_columns:
        for key in (name, attribute):
            for operation in operations:
                with pytest.raises(ValueError, match="managed by WorkClaimSpec"):
                    operation({key: "not allowed"})


def test_reclaim_expired_returns_retryable_rows_and_values(db_session, mixin_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = MixinWorkRow(
        status="processing",
        claim_token="expired-token",
        claimed_at=now - timedelta(minutes=1),
        lease_expires_at=now - timedelta(seconds=1),
        claim_attempts=1,
    )
    db_session.add(row)
    db_session.flush()

    reclaimed = reclaim_expired(
        db_session,
        mixin_spec,
        now=now,
        limit=10,
        values={"detail": "retrying"},
    )

    assert reclaimed == ReclaimResult(reclaimed=(row.id,), exhausted=())
    persisted = db_session.execute(
        select(
            MixinWorkRow.status,
            MixinWorkRow.detail,
            MixinWorkRow.claim_token,
            MixinWorkRow.lease_expires_at,
        ).where(MixinWorkRow.id == row.id)
    ).one()
    assert persisted == ("pending", "retrying", None, None)


def test_reclaim_expired_exhausts_rows_and_prevents_another_claim(
    db_session, mixin_spec
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    retryable_row = MixinWorkRow(
        status="processing",
        claim_token="retryable-token",
        claimed_at=now - timedelta(minutes=1),
        lease_expires_at=now - timedelta(seconds=1),
        claim_attempts=1,
    )
    row = MixinWorkRow(
        status="processing",
        claim_token="expired-token",
        claimed_at=now - timedelta(minutes=1),
        lease_expires_at=now - timedelta(seconds=1),
        claim_attempts=3,
    )
    db_session.add_all([retryable_row, row])
    db_session.flush()

    reclaimed = reclaim_expired(
        db_session,
        mixin_spec,
        now=now,
        limit=10,
        values={"detail": "retrying"},
        exhausted_values={"detail": "attempts exhausted"},
    )

    assert reclaimed == ReclaimResult(
        reclaimed=(retryable_row.id,), exhausted=(row.id,)
    )
    assert (
        db_session.scalar(select(MixinWorkRow.status).where(MixinWorkRow.id == row.id))
        == "error"
    )
    assert (
        db_session.scalar(select(MixinWorkRow.detail).where(MixinWorkRow.id == row.id))
        == "attempts exhausted"
    )
    assert (
        try_claim(
            db_session,
            mixin_spec,
            row.id,
            now=now,
            lease=timedelta(seconds=10),
        )
        is None
    )


def test_max_attempts_blocks_takeover_of_an_expired_claim(db_session, mixin_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = MixinWorkRow(
        status="processing",
        claim_token="expired-token",
        claimed_at=now - timedelta(minutes=1),
        lease_expires_at=now - timedelta(seconds=1),
        claim_attempts=3,
    )
    db_session.add(row)
    db_session.flush()

    assert (
        try_claim(db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=10))
        is None
    )
    assert (
        db_session.scalar(
            select(MixinWorkRow.claim_token).where(MixinWorkRow.id == row.id)
        )
        == "expired-token"
    )


def test_max_attempts_does_not_block_a_row_reset_to_claimable(db_session, mixin_spec):
    # A consumer that re-queues an exhausted row (zoo: error -> pending on a
    # re-POST) must be able to claim it again even if attempts is at the cap.
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = MixinWorkRow(status="pending", claim_attempts=3)
    db_session.add(row)
    db_session.flush()

    claim = try_claim(
        db_session, mixin_spec, row.id, now=now, lease=timedelta(seconds=10)
    )

    assert claim is not None
    assert claim.attempts == 4


def test_agent_style_claim_uses_stale_after_for_expiry(db_session, agent_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = AgentWorkRow(
        status="processing",
        claim_token="old-token",
        claimed_at=now - timedelta(minutes=10),
        target_worker="worker-a",
    )
    db_session.add(row)
    db_session.flush()

    with pytest.raises(ValueError, match="stale_after is required"):
        try_claim(db_session, agent_spec, row.id, now=now, lease=None)
    claim = try_claim(
        db_session,
        agent_spec,
        row.id,
        now=now,
        lease=None,
        stale_after=timedelta(minutes=5),
    )

    assert claim is not None
    assert claim.token != "old-token"
    assert claim.claimed_at == now
    assert reclaim_expired(
        db_session,
        agent_spec,
        now=now + timedelta(minutes=10),
        limit=5,
        stale_after=timedelta(minutes=5),
    ) == ReclaimResult(reclaimed=(row.id,), exhausted=())


def test_agent_style_claim_finishes_and_releases_without_a_lease(
    db_session, agent_spec
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        AgentWorkRow(status="pending", target_worker="worker-a"),
        AgentWorkRow(status="pending", target_worker="worker-a"),
    ]
    db_session.add_all(rows)
    db_session.flush()
    claims = [
        try_claim(
            db_session,
            agent_spec,
            row.id,
            now=now,
            lease=None,
            stale_after=timedelta(minutes=5),
        )
        for row in rows
    ]
    assert all(claim is not None for claim in claims)

    assert finish(db_session, agent_spec, claims[0], status="done")
    assert release(db_session, agent_spec, claims[1], status="pending")
    assert (
        db_session.scalar(
            select(AgentWorkRow.status).where(AgentWorkRow.id == rows[0].id)
        )
        == "done"
    )
    assert (
        db_session.scalar(
            select(AgentWorkRow.status).where(AgentWorkRow.id == rows[1].id)
        )
        == "pending"
    )


def test_advance_moves_between_owned_statuses_before_finish(db_session, agent_spec):
    row = AgentWorkRow(status="pending", target_worker="worker-a")
    db_session.add(row)
    db_session.flush()
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    claim = try_claim(
        db_session,
        agent_spec,
        row.id,
        now=now,
        lease=None,
        stale_after=timedelta(minutes=5),
    )
    assert claim is not None

    with pytest.raises(ValueError, match="finish status must not"):
        finish(db_session, agent_spec, claim, status="running")
    with pytest.raises(ValueError, match="advance status must be one of spec.owned"):
        advance(db_session, agent_spec, claim, status="done")
    assert advance(db_session, agent_spec, claim, status="running")
    assert (
        db_session.scalar(select(AgentWorkRow.status).where(AgentWorkRow.id == row.id))
        == "running"
    )
    assert finish(db_session, agent_spec, claim, status="done")


def test_reclaim_expired_reclaims_an_owned_running_status(db_session, agent_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = AgentWorkRow(
        status="running",
        claim_token="expired-token",
        claimed_at=now - timedelta(minutes=10),
        target_worker="worker-a",
    )
    db_session.add(row)
    db_session.flush()

    result = reclaim_expired(
        db_session,
        agent_spec,
        now=now,
        limit=1,
        stale_after=timedelta(minutes=5),
    )

    assert result == ReclaimResult(reclaimed=(row.id,), exhausted=())
    assert (
        db_session.scalar(select(AgentWorkRow.status).where(AgentWorkRow.id == row.id))
        == "pending"
    )


def test_claim_without_commit_rolls_back_on_session_close(db_session, mixin_spec):
    row = MixinWorkRow(status="pending")
    db_session.add(row)
    db_session.commit()
    row_id = row.id

    try_claim(
        db_session,
        mixin_spec,
        row_id,
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        lease=timedelta(seconds=10),
    )
    db_session.close()
    with Session(db_session.get_bind()) as check_session:
        assert (
            check_session.scalar(
                select(MixinWorkRow.status).where(MixinWorkRow.id == row_id)
            )
            == "pending"
        )


def test_spec_validation_reports_missing_columns():
    class MissingClaimFields(BaseModelAuto):
        __tablename__ = "work_claim_missing_fields"

        status: Mapped[str] = mapped_column(String(20), nullable=False)

    with pytest.raises(ValueError, match="token_column is required"):
        WorkClaimSpec(
            model=MissingClaimFields,
            status_column=MissingClaimFields.status,
            claimable=("pending",),
            claimed="processing",
            on_expired="pending",
        )
    with pytest.raises(ValueError, match="model must be a mapped SQLAlchemy class"):
        WorkClaimSpec(
            model=object,
            status_column=PVWorkRow.status,
            claimable=("pending",),
            claimed="processing",
            on_expired="pending",
        )
    with pytest.raises(ValueError, match="at least one of claimed_at_column"):
        WorkClaimSpec(
            model=PVWorkRow,
            status_column=PVWorkRow.status,
            claimable=("pending",),
            claimed="processing",
            on_expired="failed",
            token_column=PVWorkRow.owner_token,
            claimed_at_column=NO_COLUMN,
            lease_expires_column=NO_COLUMN,
        )
    with pytest.raises(ValueError, match="max_attempts requires attempts_column"):
        WorkClaimSpec(
            model=PVWorkRow,
            status_column=PVWorkRow.status,
            claimable=("pending",),
            claimed="processing",
            on_expired="failed",
            token_column=PVWorkRow.owner_token,
            claimed_at_column=NO_COLUMN,
            max_attempts=3,
            exhausted="error",
        )
    with pytest.raises(ValueError, match="max_attempts requires an exhausted"):
        WorkClaimSpec(
            model=MixinWorkRow,
            status_column=MixinWorkRow.status,
            claimable=("pending",),
            claimed="processing",
            on_expired="pending",
            max_attempts=3,
        )


def test_spec_validation_enforces_owned_status_sets():
    base = {
        "model": MixinWorkRow,
        "status_column": MixinWorkRow.status,
        "claimable": ("pending",),
        "claimed": "processing",
        "on_expired": "pending",
    }

    def make_spec(**overrides):
        options = {**base, **overrides}
        return WorkClaimSpec(**options)

    with pytest.raises(ValueError, match="claimed must be one of spec.owned"):
        make_spec(owned=("running",))
    with pytest.raises(ValueError, match="claimable and owned statuses"):
        make_spec(claimable=("pending", "processing"), owned=("processing",))
    with pytest.raises(ValueError, match="on_expired must not"):
        make_spec(owned=("processing", "failed"), on_expired="failed")
    with pytest.raises(ValueError, match="exhausted must be outside"):
        make_spec(owned=("processing",), exhausted="processing")
    with pytest.raises(ValueError, match="exhausted must be outside"):
        make_spec(exhausted="pending")


def test_operation_argument_validation(db_session, agent_spec, pv_spec):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        claim_next(db_session, agent_spec, now=datetime(2026, 1, 1), lease=None)
    with pytest.raises(ValueError, match="lease must be None"):
        claim_next(
            db_session,
            agent_spec,
            now=now,
            lease=timedelta(seconds=1),
        )
    with pytest.raises(ValueError, match="lease is required"):
        claim_next(db_session, pv_spec, now=now, lease=None)
    with pytest.raises(ValueError, match="renew requires a lease_expires_column"):
        renew(
            db_session,
            agent_spec,
            None,
            now=now,
            lease=timedelta(seconds=1),
        )
