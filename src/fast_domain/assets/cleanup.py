"""Registry helpers for project-owned asset link cleanup."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Iterator

from repom import AsyncBaseRepository, BaseRepository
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
        if getattr(model, "deleted_at", None) is None:
            raise AttributeError(
                f"{model.__name__} must define deleted_at for asset link cleanup"
            )
        registration = AssetLinkRegistration(model=model, asset_fk=asset_fk)
        if registration not in self._registrations:
            self._registrations.append(registration)

    def soft_delete_for_asset(self, session: Session, asset_id: int) -> int:
        return self.soft_delete_for_assets(session, [asset_id])

    def soft_delete_for_assets(self, session: Session, asset_ids: Iterable[int]) -> int:
        total = 0
        for repository, filters in self._iter_cleanup_targets(
            BaseRepository, session, asset_ids
        ):
            total += repository.bulk_delete(filters=filters)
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
        total = 0
        for repository, filters in self._iter_cleanup_targets(
            AsyncBaseRepository, session, asset_ids
        ):
            total += await repository.bulk_delete(filters=filters)
        return total

    def purge_for_asset(self, session: Session, asset_id: int) -> int:
        return self.purge_for_assets(session, [asset_id])

    def purge_for_assets(self, session: Session, asset_ids: Iterable[int]) -> int:
        total = 0
        for repository, filters in self._iter_cleanup_targets(
            BaseRepository, session, asset_ids
        ):
            total += repository.bulk_permanent_delete(filters=filters)
        return total

    def _iter_cleanup_targets(
        self,
        repository_class: type[Any],
        session: Session | AsyncSession,
        asset_ids: Iterable[int],
    ) -> Iterator[tuple[Any, list[Any]]]:
        """Yield a repository and its asset filter for each registered model.

        Models come in registration order, each with a ``repository_class``
        instance bound to ``session``. The caller picks the sync or async
        repository class and runs the bulk operation, so a model is only
        looked at after the operation on the model before it has returned.
        Nothing is yielded when ``asset_ids`` is empty.
        """
        target_ids = self._normalize_asset_ids(asset_ids)
        if not target_ids:
            return

        for registration in self._registrations:
            repository = repository_class(registration.model, session=session)
            asset_fk_column = getattr(registration.model, registration.asset_fk)
            yield repository, [asset_fk_column.in_(target_ids)]

    @staticmethod
    def _normalize_asset_ids(asset_ids: Iterable[int]) -> list[int]:
        return list(dict.fromkeys(asset_ids))


asset_link_registry = AssetLinkRegistry()
