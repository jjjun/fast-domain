"""Fail-closed ownership for resources whose work cannot be verified locally."""

import os
import secrets
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from repom.custom_types.ListJSON import listjson_filter
from sqlalchemy import inspect, or_, select

from fast_domain.invoke.duplicate_guard import acquire_duplicate_guards
from fast_domain.invoke.models import (
    RemoteResourceOwnership,
    RemoteResourceRecoveryAudit,
    TaskLog,
    TaskStatus,
)

REMOTE_FAIL_CLOSED = "remote_fail_closed"


class RemoteResourceOwnershipError(Exception):
    """A remote resource ownership operation could not be completed safely."""


class RemoteResourceBusyError(RemoteResourceOwnershipError):
    """A remote resource remains held or quarantined."""


@dataclass(frozen=True)
class RemoteResourceClaim:
    resource_key: str
    token: str


def _host_id() -> str:
    return socket.gethostname()


class RemoteResourceOwnershipService:
    """Transactional ownership API for domain-owned remote resource holders.

    The service deliberately supports PostgreSQL only. Its advisory transaction
    locks and row locks provide the cross-process boundary required for a
    fail-closed resource; SQLite's process-local test locking is insufficient.
    """

    def __init__(self, session):
        self.session = session

    def get_ownership(self, resource_key: str) -> RemoteResourceOwnership | None:
        return self.session.execute(
            select(RemoteResourceOwnership).where(
                RemoteResourceOwnership.resource_key == resource_key
            )
        ).scalar_one_or_none()

    def acquire(
        self,
        resource_keys: Iterable[str],
        *,
        task_log_id: int | None = None,
        policy: str = REMOTE_FAIL_CLOSED,
    ) -> tuple[RemoteResourceClaim, ...]:
        if isinstance(resource_keys, str):
            raise ValueError("resource_keys must be a collection of nonblank strings")
        raw_keys = tuple(resource_keys)
        if any(
            not isinstance(key, str) or not key.strip() or key != key.strip()
            for key in raw_keys
        ):
            raise ValueError("resource_keys must contain canonical nonblank strings")
        keys = tuple(sorted(set(raw_keys)))
        if policy != REMOTE_FAIL_CLOSED:
            raise ValueError("unsupported remote resource policy")
        if not keys:
            return ()
        with acquire_duplicate_guards(
            self.session, [f"resource:{key}" for key in keys]
        ):
            return self._acquire_locked(keys, task_log_id=task_log_id, policy=policy)

    def _acquire_locked(
        self,
        keys: Iterable[str],
        *,
        task_log_id: int | None = None,
        policy: str = REMOTE_FAIL_CLOSED,
    ) -> tuple[RemoteResourceClaim, ...]:
        """Acquire inside the caller's common resource advisory-lock boundary."""
        if self.session.get_bind().dialect.name != "postgresql":
            raise RemoteResourceOwnershipError(
                "remote_fail_closed requires PostgreSQL transactional locking"
            )

        if not inspect(self.session.get_bind()).has_table("remote_resource_ownerships"):
            raise RemoteResourceOwnershipError(
                "remote_fail_closed migration is not applied; run alembic upgrade head"
            )

        existing = (
            self.session.execute(
                select(RemoteResourceOwnership)
                .where(RemoteResourceOwnership.resource_key.in_(keys))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .scalars()
            .all()
        )
        by_key = {ownership.resource_key: ownership for ownership in existing}
        for key in keys:
            ownership = by_key.get(key)
            if ownership and ownership.status in {"held", "quarantined"}:
                raise RemoteResourceBusyError(
                    f"Remote resource '{key}' is {ownership.status}"
                )

        legacy_logs = (
            self.session.execute(
                select(TaskLog).where(
                    TaskLog.status.in_(
                        [TaskStatus.queued.value, TaskStatus.running.value]
                    ),
                    or_(
                        *(
                            listjson_filter(TaskLog.resource_keys, [key])[0]
                            for key in keys
                        )
                    ),
                )
            )
            .scalars()
            .all()
        )
        for log in legacy_logs:
            if (log.option_json or {}).get("resource_policy") == REMOTE_FAIL_CLOSED:
                continue
            if log.id != task_log_id and any(
                key in (log.resource_keys or []) for key in keys
            ):
                raise RemoteResourceBusyError(
                    "Remote resource is held by an active TaskLog"
                )

        now = datetime.now(timezone.utc)
        claims = []
        for key in keys:
            token = secrets.token_urlsafe(32)
            ownership = by_key.get(key)
            if ownership is None:
                ownership = RemoteResourceOwnership(
                    resource_key=key,
                    policy=policy,
                    status="held",
                    token=token,
                    host_id=_host_id(),
                    pid=os.getpid(),
                    task_log_id=task_log_id,
                    acquired_at=now,
                    released_at=None,
                    quarantine_reason="",
                )
                self.session.add(ownership)
            else:
                ownership.policy = policy
                ownership.status = "held"
                ownership.token = token
                ownership.host_id = _host_id()
                ownership.pid = os.getpid()
                ownership.task_log_id = task_log_id
                ownership.acquired_at = now
                ownership.released_at = None
                ownership.quarantine_reason = ""
            claims.append(RemoteResourceClaim(key, token))
        self.session.flush()
        return tuple(claims)

    def release(self, claim: RemoteResourceClaim) -> bool:
        ownership = self.session.execute(
            select(RemoteResourceOwnership)
            .where(RemoteResourceOwnership.resource_key == claim.resource_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (
            ownership is None
            or ownership.token != claim.token
            or ownership.status != "held"
        ):
            return False
        ownership.status = "released"
        ownership.released_at = datetime.now(timezone.utc)
        # Sessions may run with autoflush=False; later populate_existing
        # selects must not reload the still-held row over this change.
        self.session.flush()
        return True

    def get_claims_for_task_log(
        self, task_log_id: int
    ) -> tuple[RemoteResourceClaim, ...]:
        ownerships = (
            self.session.execute(
                select(RemoteResourceOwnership)
                .where(RemoteResourceOwnership.task_log_id == task_log_id)
                .where(RemoteResourceOwnership.status == "held")
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .scalars()
            .all()
        )
        return tuple(
            RemoteResourceClaim(ownership.resource_key, ownership.token)
            for ownership in ownerships
        )

    def quarantine_task_log(self, task_log_id: int, reason: str) -> None:
        records = (
            self.session.execute(
                select(RemoteResourceOwnership)
                .where(RemoteResourceOwnership.task_log_id == task_log_id)
                .where(RemoteResourceOwnership.status == "held")
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .scalars()
            .all()
        )
        for ownership in records:
            ownership.status = "quarantined"
            ownership.quarantine_reason = reason
        self.session.flush()

    def recover(
        self,
        *,
        resource_key: str,
        expected_token: str,
        confirmed_stopped: bool,
        actor: str,
        reason: str,
        evidence: str,
    ) -> bool:
        if confirmed_stopped is not True or not all(
            isinstance(value, str) and value.strip()
            for value in (actor, reason, evidence)
        ):
            raise ValueError("confirmation, actor, reason, and evidence are required")
        ownership = self.session.execute(
            select(RemoteResourceOwnership)
            .where(RemoteResourceOwnership.resource_key == resource_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if ownership is None or ownership.token != expected_token:
            return False
        if ownership.status not in {"held", "quarantined"}:
            return False
        now = datetime.now(timezone.utc)
        self.session.add(
            RemoteResourceRecoveryAudit(
                resource_key=resource_key,
                ownership_id=ownership.id,
                token=expected_token,
                actor=actor,
                reason=reason,
                evidence=evidence,
                confirmed_stopped=True,
                recovered_at=now,
                previous_host_id=ownership.host_id,
                previous_pid=ownership.pid,
                previous_task_log_id=ownership.task_log_id,
                previous_acquired_at=ownership.acquired_at,
                previous_status=ownership.status,
                previous_policy=ownership.policy,
                previous_quarantine_reason=ownership.quarantine_reason,
            )
        )
        ownership.status = "released"
        ownership.released_at = now
        ownership.quarantine_reason = "operator confirmed stopped work"
        self.session.flush()
        return True
