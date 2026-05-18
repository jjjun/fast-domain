"""Registry helpers for project-owned asset link cleanup."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Iterable

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class AssetLinkRegistration:
    model: type[Any]
    asset_fk: str = "asset_item_id"


class AssetLinkRegistry:
    """Dispatch bulk cleanup operations across registered asset link models."""

    def __init__(self) -> None:
        self._registrations: list[AssetLinkRegistration] = []

    @property
    def registrations(self) -> tuple[AssetLinkRegistration, ...]:
        return tuple(self._registrations)

    def register(
        self,
        model: type[Any],
        *,
        asset_fk: str = "asset_item_id",
    ) -> None:
        registration = AssetLinkRegistration(model=model, asset_fk=asset_fk)
        if registration not in self._registrations:
            self._registrations.append(registration)

    def soft_delete_for_asset(self, session: Session, asset_id: int) -> int:
        return self.soft_delete_for_assets(session, [asset_id])

    def soft_delete_for_assets(self, session: Session, asset_ids: Iterable[int]) -> int:
        target_ids = self._normalize_asset_ids(asset_ids)
        if not target_ids:
            return 0

        total = 0
        now = datetime.now(UTC)
        for registration in self._registrations:
            statement = self._build_soft_delete_statement(registration, target_ids, now)
            result = session.execute(statement)
            total += int(getattr(result, "rowcount", 0) or 0)
        if total:
            session.flush()
        return total

    async def async_soft_delete_for_asset(
        self,
        session: AsyncSession,
        asset_id: int,
    ) -> int:
        return await self.async_soft_delete_for_assets(session, [asset_id])

    async def async_soft_delete_for_assets(
        self,
        session: AsyncSession,
        asset_ids: Iterable[int],
    ) -> int:
        target_ids = self._normalize_asset_ids(asset_ids)
        if not target_ids:
            return 0

        total = 0
        now = datetime.now(UTC)
        for registration in self._registrations:
            statement = self._build_soft_delete_statement(registration, target_ids, now)
            result = await session.execute(statement)
            total += int(getattr(result, "rowcount", 0) or 0)
        if total:
            await session.flush()
        return total

    def purge_for_asset(self, session: Session, asset_id: int) -> int:
        return self.purge_for_assets(session, [asset_id])

    def purge_for_assets(self, session: Session, asset_ids: Iterable[int]) -> int:
        target_ids = self._normalize_asset_ids(asset_ids)
        if not target_ids:
            return 0

        total = 0
        for registration in self._registrations:
            statement = delete(registration.model).where(
                getattr(registration.model, registration.asset_fk).in_(target_ids)
            )
            result = session.execute(statement)
            total += int(getattr(result, "rowcount", 0) or 0)
        if total:
            session.flush()
        return total

    @staticmethod
    def _build_soft_delete_statement(
        registration: AssetLinkRegistration,
        asset_ids: list[int],
        deleted_at: datetime,
    ) -> Any:
        model = registration.model
        asset_fk_column = getattr(model, registration.asset_fk)
        deleted_at_column = getattr(model, "deleted_at", None)
        if deleted_at_column is not None:
            return (
                update(model)
                .where(
                    asset_fk_column.in_(asset_ids),
                    deleted_at_column.is_(None),
                )
                .values(deleted_at=deleted_at)
            )

        is_deleted_column = getattr(model, "is_deleted", None)
        if is_deleted_column is not None:
            return (
                update(model)
                .where(
                    asset_fk_column.in_(asset_ids),
                    is_deleted_column.is_(False),
                )
                .values(is_deleted=True)
            )

        raise AttributeError(
            f"{model.__name__} must define deleted_at or is_deleted for asset link cleanup"
        )

    @staticmethod
    def _normalize_asset_ids(asset_ids: Iterable[int]) -> list[int]:
        return list(dict.fromkeys(asset_ids))


asset_link_registry = AssetLinkRegistry()
