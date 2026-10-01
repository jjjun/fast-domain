from __future__ import annotations

from repom import AsyncBaseRepository
from repom.database import (
    Base,
    get_async_engine,
    get_reusable_async_transaction,
    get_reusable_sync_transaction,
)
from repom.repositories.base_repository import BaseRepository
from sqlalchemy import ForeignKey, String, delete
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column, relationship, selectinload

from fast_domain.endpoints.read import read_endpoint
from fast_domain.repom import BaseModelAuto


class InternalSessionReadParent(BaseModelAuto):
    __tablename__ = "internal_session_read_parents"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    children: Mapped[list[InternalSessionReadChild]] = relationship(
        back_populates="parent",
    )


class InternalSessionReadChild(BaseModelAuto):
    __tablename__ = "internal_session_read_children"

    parent_id: Mapped[int] = mapped_column(
        ForeignKey("internal_session_read_parents.id"),
        nullable=False,
    )
    text: Mapped[str] = mapped_column(String(100), nullable=False)
    parent: Mapped[InternalSessionReadParent] = relationship(
        back_populates="children",
    )


class SyncInternalSessionReadRepository(BaseRepository[InternalSessionReadParent]):
    default_options = [selectinload(InternalSessionReadParent.children)]


class AsyncInternalSessionReadRepository(AsyncBaseRepository[InternalSessionReadParent]):
    default_options = [selectinload(InternalSessionReadParent.children)]


def test_read_endpoint_internal_session_keeps_eager_loaded_sync_relationship():
    parent_id = None

    try:
        with get_reusable_sync_transaction() as session:
            parent = InternalSessionReadParent(
                name="sync parent",
                children=[InternalSessionReadChild(text="sync child")],
            )
            session.add(parent)
            session.flush()
            parent_id = parent.id

        @read_endpoint(SyncInternalSessionReadRepository, lookup_field="id")
        def read_parent(parent_id: int, _item_result: dict = None):
            _item_result["item"]["child_texts"] = [
                child.text for child in _item_result["_model"].children
            ]
            return _item_result

        result = read_parent(parent_id=parent_id)

        assert result["item"]["name"] == "sync parent"
        assert result["item"]["child_texts"] == ["sync child"]
    finally:
        if parent_id is not None:
            with get_reusable_sync_transaction() as session:
                session.execute(
                    delete(InternalSessionReadChild).where(
                        InternalSessionReadChild.parent_id == parent_id
                    )
                )
                session.execute(
                    delete(InternalSessionReadParent).where(
                        InternalSessionReadParent.id == parent_id
                    )
                )


async def test_read_endpoint_internal_session_keeps_eager_loaded_async_relationship():
    async_engine: AsyncEngine = await get_async_engine()
    async with async_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    parent_id = None

    try:
        async with get_reusable_async_transaction() as session:
            parent = InternalSessionReadParent(
                name="async parent",
                children=[InternalSessionReadChild(text="async child")],
            )
            session.add(parent)
            await session.flush()
            parent_id = parent.id

        @read_endpoint(AsyncInternalSessionReadRepository, lookup_field="id")
        async def read_parent(parent_id: int, _item_result: dict = None):
            _item_result["item"]["child_texts"] = [
                child.text for child in _item_result["_model"].children
            ]
            return _item_result

        result = await read_parent(parent_id=parent_id)

        assert result["item"]["name"] == "async parent"
        assert result["item"]["child_texts"] == ["async child"]
    finally:
        if parent_id is not None:
            async with get_reusable_async_transaction() as session:
                await session.execute(
                    delete(InternalSessionReadChild).where(
                        InternalSessionReadChild.parent_id == parent_id
                    )
                )
                await session.execute(
                    delete(InternalSessionReadParent).where(
                        InternalSessionReadParent.id == parent_id
                    )
                )
