"""Read and maintain asset retry backlogs across registered job kinds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.services.retryable_kinds import (
    PERMANENT_DISABLED_REASON,
    RETRYABLE_KINDS,
    RetryableKind,
    RetryableKindConfig,
    resolve_retryable_kind,
)

DEFAULT_ABANDON_REASON = "retry_exhausted"


@dataclass(frozen=True)
class RetryBacklogCounts:
    retrying: int
    exhausted: int
    abandoned: int


@dataclass(frozen=True)
class RetryMaintenanceCounts:
    matched: int
    changed: int


class AssetRetryMaintenanceService:
    """Summarize, abandon, and reinstate failed asset maintenance retries."""

    def __init__(self, session: Session):
        self.session = session

    def get_backlog(
        self,
        kinds: Iterable[RetryableKind | str] | None = None,
    ) -> dict[RetryableKind, RetryBacklogCounts]:
        self.session.flush()
        counts: dict[RetryableKind, RetryBacklogCounts] = {}
        for kind in _resolve_kinds(kinds):
            kind_config = RETRYABLE_KINDS[kind]
            policy = kind_config.policy_factory()
            failed = kind_config.status_column.in_(kind_config.failed_statuses)
            enabled = kind_config.disabled_at_column.is_(None)
            retrying = (
                failed
                & enabled
                & (kind_config.retry_count_column < policy.max_retries)
            )
            exhausted = (
                failed
                & enabled
                & (kind_config.retry_count_column >= policy.max_retries)
            )
            abandoned = kind_config.disabled_at_column.is_not(None)

            row = _active_query(self.session, kind_config).with_entities(
                func.sum(case((retrying, 1), else_=0)),
                func.sum(case((exhausted, 1), else_=0)),
                func.sum(case((abandoned, 1), else_=0)),
            ).one()
            counts[kind] = RetryBacklogCounts(
                retrying=int(row[0] or 0),
                exhausted=int(row[1] or 0),
                abandoned=int(row[2] or 0),
            )
        return counts

    def abandon_exhausted(
        self,
        kinds: Iterable[RetryableKind | str] | None = None,
        *,
        reason: str = DEFAULT_ABANDON_REASON,
        execute: bool = False,
    ) -> dict[RetryableKind, RetryMaintenanceCounts]:
        """Disable exhausted failed rows, with writes disabled unless requested."""
        if reason == PERMANENT_DISABLED_REASON:
            raise ValueError(
                "reason 'permanent' is reserved for the YouTube download failure path"
            )
        if not reason.strip():
            raise ValueError("reason must not be empty")

        self.session.flush()
        now = datetime.now(timezone.utc)
        results: dict[RetryableKind, RetryMaintenanceCounts] = {}
        for kind in _resolve_kinds(kinds):
            kind_config = RETRYABLE_KINDS[kind]
            policy = kind_config.policy_factory()
            selection = _failed_enabled_exhausted(kind_config, policy.max_retries)
            matched = _active_query(self.session, kind_config).filter(selection).count()
            changed = 0
            if execute and matched:
                changed = self._update_rows(
                    kind_config,
                    selection,
                    {
                        kind_config.disabled_at_column.key: now,
                        kind_config.disabled_reason_column.key: reason,
                    },
                )
            results[kind] = RetryMaintenanceCounts(matched=matched, changed=changed)
        return results

    def reinstate_abandoned(
        self,
        kinds: Iterable[RetryableKind | str] | None = None,
        *,
        include_permanent: bool = False,
        execute: bool = False,
    ) -> dict[RetryableKind, RetryMaintenanceCounts]:
        """Clear operator-disabled retry metadata and reset retry counts."""
        self.session.flush()
        results: dict[RetryableKind, RetryMaintenanceCounts] = {}
        for kind in _resolve_kinds(kinds):
            kind_config = RETRYABLE_KINDS[kind]
            selection = kind_config.disabled_at_column.is_not(None)
            if not include_permanent:
                selection &= (
                    kind_config.disabled_reason_column.is_(None)
                    | (kind_config.disabled_reason_column != PERMANENT_DISABLED_REASON)
                )

            matched = _active_query(self.session, kind_config).filter(selection).count()
            changed = 0
            if execute and matched:
                changed = self._update_rows(
                    kind_config,
                    selection,
                    {
                        kind_config.disabled_at_column.key: None,
                        kind_config.disabled_reason_column.key: "",
                        kind_config.retry_count_column.key: 0,
                    },
                )
            results[kind] = RetryMaintenanceCounts(matched=matched, changed=changed)
        return results

    def _update_rows(
        self,
        kind_config: RetryableKindConfig,
        selection,
        values: dict[str, object],
    ) -> int:
        statement = update(kind_config.model).where(selection)
        if kind_config.model is AssetItemModel:
            statement = statement.where(
                AssetItemModel.deleted_at.is_(None),
                AssetItemModel.type.in_(kind_config.asset_types),
            )
        else:
            active_asset_ids = select(AssetItemModel.id).where(
                AssetItemModel.deleted_at.is_(None),
                AssetItemModel.type.in_(kind_config.asset_types),
            )
            statement = statement.where(
                kind_config.model.asset_item_id.in_(active_asset_ids)
            )

        result = self.session.execute(
            statement.values(**values).execution_options(synchronize_session="fetch")
        )
        return max(0, int(result.rowcount or 0))


def _resolve_kinds(
    kinds: Iterable[RetryableKind | str] | None,
) -> tuple[RetryableKind, ...]:
    if kinds is None:
        return tuple(RETRYABLE_KINDS)
    if isinstance(kinds, (RetryableKind, str)):
        kinds = (kinds,)
    resolved = tuple(dict.fromkeys(resolve_retryable_kind(kind) for kind in kinds))
    return resolved


def _active_query(session: Session, kind_config: RetryableKindConfig):
    query = session.query(kind_config.model)
    if kind_config.model is AssetItemModel:
        return query.filter(
            AssetItemModel.deleted_at.is_(None),
            AssetItemModel.type.in_(kind_config.asset_types),
        )
    return (
        query.join(
            AssetItemModel,
            AssetItemModel.id == kind_config.model.asset_item_id,
        )
        .filter(
            AssetItemModel.deleted_at.is_(None),
            AssetItemModel.type.in_(kind_config.asset_types),
        )
    )


def _failed_enabled_exhausted(kind_config: RetryableKindConfig, max_retries: int):
    return (
        kind_config.status_column.in_(kind_config.failed_statuses)
        & kind_config.disabled_at_column.is_(None)
        & (kind_config.retry_count_column >= max_retries)
    )
