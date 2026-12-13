from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Select, Uuid, event, insert, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, ORMExecuteState, Session, mapped_column
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ClauseElement, ColumnElement, TextClause
from sqlalchemy.sql.roles import OrderByRole

from app.core.errors import AppError
from app.db.base import Base, RecordMixin

_scope_bypass: ContextVar[str | None] = ContextVar("scope_bypass", default=None)


class OwnedMixin(RecordMixin):
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), index=True, nullable=False
    )


class ProjectChildMixin(OwnedMixin):
    project_id: Mapped[UUID]


@contextmanager
def unscoped(reason: str) -> Iterator[None]:
    if not reason.strip():
        raise ValueError("Unscoped access requires a reason")
    token = _scope_bypass.set(reason)
    try:
        yield
    finally:
        _scope_bypass.reset(token)


def _owned_tables() -> set[ClauseElement]:
    return {
        mapper.local_table
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
    }


def select_from_visible[*Columns](
    build: Callable[..., Select[*Columns]], *sources: Select[*tuple[Any, ...]]
) -> Select[*Columns]:
    """Compose a read whose owned rows come exclusively from scoped subqueries."""
    if not sources or any(
        source.get_execution_options().get("owner_scope") is not True
        for source in sources
    ):
        raise RuntimeError("Composed read requires scoped sources")
    subqueries = tuple(source.subquery() for source in sources)
    statement = build(*subqueries)
    owned_tables = _owned_tables()
    visited: set[ClauseElement] = set(subqueries)
    pending: list[ClauseElement] = [statement]
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        if node in owned_tables or getattr(node, "table", None) in owned_tables:
            raise RuntimeError("Composed read references an unscoped owned table")
        visited.add(node)
        pending.extend(node.get_children())
    return statement.execution_options(owner_scope=True)


@event.listens_for(Session, "do_orm_execute")
def require_owner_scope(state: ORMExecuteState) -> None:
    if _scope_bypass.get() is not None:
        return
    statement = state.statement
    if not isinstance(statement, ClauseElement):
        return
    nodes = tuple(visitors.iterate(statement))
    if any(isinstance(node, TextClause) for node in nodes):
        raise RuntimeError("Textual SQL requires unscoped access")
    if (
        state.is_relationship_load
        or state.is_column_load
        or not (state.is_select or state.is_update or state.is_delete)
        or state.execution_options.get("owner_scope") is True
    ):
        return
    owned_tables = _owned_tables()
    # Check both ORM entities and SQL expression nodes (joins, aliases and subqueries).
    if any(issubclass(mapper.class_, OwnedMixin) for mapper in state.all_mappers):
        raise RuntimeError("Owned statement requires an owner scope")
    for node in nodes:
        table = getattr(node, "table", None)
        if node in owned_tables or table in owned_tables:
            raise RuntimeError("Owned statement requires an owner scope")


@event.listens_for(Session, "before_flush")
def guard_owned_flush(
    session: Session, flush_context: object, instances: object
) -> None:
    # Existing owned rows may be edited in place without changing their identity.
    for row in session.dirty | session.deleted:
        if (
            isinstance(row, OwnedMixin)
            and inspect(row).attrs.owner_id.history.has_changes()
        ):
            raise RuntimeError("Owned record owner_id is immutable")
        if (
            isinstance(row, ProjectChildMixin)
            and inspect(row).attrs.project_id.history.has_changes()
        ):
            raise RuntimeError("Project child project_id is immutable")
    if _scope_bypass.get() is None and any(
        isinstance(row, OwnedMixin) for row in session.new | session.deleted
    ):
        raise RuntimeError(
            "Owned record flush inserts and deletes require unscoped access"
        )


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

    async def get(self, identifier: UUID, *, for_update: bool = False) -> Model:
        statement = self.select_visible(self.model.id == identifier)
        if for_update:
            statement = statement.with_for_update()
        row = await self.session.scalar(statement)
        if row is None:
            raise AppError("not_found", 404)
        return row

    def select_visible(self, *extra: ColumnElement[bool]) -> Select[Model]:
        return (
            select(self.model)
            .where(*self.filters, *extra)
            .execution_options(owner_scope=True)
        )

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int | None = 50,
        extra: tuple[ColumnElement[bool], ...] = (),
        newest_first: bool = False,
        order_by: tuple[OrderByRole, ...] = (),
    ) -> list[Model]:
        created_at, identifier = self.model.created_at, self.model.id
        order = (
            (created_at.desc(), identifier.desc())
            if newest_first
            else (created_at.asc(), identifier.asc())
        )
        rows = await self.session.scalars(
            self.select_visible(*extra)
            .order_by(*(order_by or order))
            .offset(offset)
            .limit(limit)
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
