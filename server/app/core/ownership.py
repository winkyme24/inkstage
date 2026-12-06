from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import ForeignKey, Uuid, event, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, ORMExecuteState, Session, mapped_column
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ClauseElement, ColumnElement

from app.core.errors import AppError
from app.db.base import Base, RecordMixin

_scope_bypass: ContextVar[str | None] = ContextVar("scope_bypass", default=None)


class OwnedMixin(RecordMixin):
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), index=True, nullable=False
    )


@contextmanager
def unscoped(reason: str) -> Iterator[None]:
    if not reason.strip():
        raise ValueError("Unscoped access requires a reason")
    token = _scope_bypass.set(reason)
    try:
        yield
    finally:
        _scope_bypass.reset(token)


@event.listens_for(Session, "do_orm_execute")
def require_owner_scope(state: ORMExecuteState) -> None:
    if (
        state.is_relationship_load
        or state.is_column_load
        or not (state.is_select or state.is_update or state.is_delete)
        or state.execution_options.get("owner_scope") is True
        or _scope_bypass.get() is not None
    ):
        return
    owned_tables = {
        mapper.local_table
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
    }
    # Check both ORM entities and SQL expression nodes (joins, aliases and subqueries).
    if any(issubclass(mapper.class_, OwnedMixin) for mapper in state.all_mappers):
        raise RuntimeError("Owned statement requires an owner scope")
    statement = state.statement
    if not isinstance(statement, ClauseElement):
        return
    for node in visitors.iterate(statement):
        table = getattr(node, "table", None)
        if node in owned_tables or table in owned_tables:
            raise RuntimeError("Owned statement requires an owner scope")


class OwnedRepository[Model: OwnedMixin]:
    def __init__(
        self,
        session: AsyncSession,
        model: type[Model],
        owner_id: UUID,
        visible: ColumnElement[bool],
    ) -> None:
        self.session = session
        self.model = model
        self.owner_id = owner_id
        self.filters = (model.owner_id == owner_id, visible)

    async def get(self, identifier: UUID) -> Model:
        row = await self.session.scalar(
            select(self.model)
            .where(*self.filters, self.model.id == identifier)
            .execution_options(owner_scope=True)
        )
        if row is None:
            raise AppError("not_found", 404)
        return row

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int = 50,
        extra: tuple[ColumnElement[bool], ...] = (),
    ) -> list[Model]:
        rows = await self.session.scalars(
            select(self.model)
            .where(*self.filters, *extra)
            .order_by(self.model.created_at, self.model.id)
            .offset(offset)
            .limit(limit)
            .execution_options(owner_scope=True)
        )
        return list(rows)

    async def create(self, **values: object) -> Model:
        values["owner_id"] = self.owner_id
        result = await self.session.scalars(
            insert(self.model)
            .values(**values)
            .returning(self.model)
            .execution_options(owner_scope=True)
        )
        return result.one()

    async def update(self, identifier: UUID, **values: object) -> Model:
        if "owner_id" in values or "id" in values:
            raise ValueError("An owned record's identity is immutable")
        if not values:
            return await self.get(identifier)
        result = await self.session.scalars(
            update(self.model)
            .where(*self.filters, self.model.id == identifier)
            .values(**values)
            .returning(self.model)
            .execution_options(
                owner_scope=True,
                populate_existing=True,
            )
        )
        row = result.one_or_none()
        if row is None:
            raise AppError("not_found", 404)
        return row

    async def soft_delete(self, identifier: UUID, **tombstone: object) -> None:
        await self.update(identifier, **tombstone)
