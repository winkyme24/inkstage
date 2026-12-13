from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ForeignKey,
    Select,
    Uuid,
    delete,
    event,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import (
    Mapped,
    ORMExecuteState,
    QueryableAttribute,
    Session,
    mapped_column,
)
from sqlalchemy.orm.interfaces import ORMOption
from sqlalchemy.sql import operators
from sqlalchemy.sql.ddl import ExecutableDDLElement
from sqlalchemy.sql.dml import Insert, Update
from sqlalchemy.sql.elements import (
    ClauseElement,
    ColumnClause,
    ColumnElement,
    Extract,
    TextClause,
    TypeClause,
    quoted_name,
)
from sqlalchemy.sql.roles import OrderByRole
from sqlalchemy.sql.selectable import ScalarValues, SelectBase, TableClause, Values
from sqlalchemy.sql.sqltypes import ARRAY
from sqlalchemy.sql.visitors import ExternallyTraversible

from app.core.errors import AppError
from app.db.base import Base, RecordMixin, batch_created_times, ordered_uuids

_scope_bypass: ContextVar[str | None] = ContextVar("scope_bypass", default=None)
_MAX_WRITE_IDS = 800


class OwnedMixin(RecordMixin):
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), index=True, nullable=False
    )


class ProjectChildMixin(OwnedMixin):
    project_id: Mapped[UUID]


@contextmanager
def unscoped(reason: str) -> Iterator[None]:
    """Allow deliberate bypass. Do not start tasks that inherit this context."""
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


def _row_expressions(
    row: Mapping[Any, object] | Sequence[object],
) -> Iterator[ClauseElement]:
    entries = (*row, *row.values()) if isinstance(row, Mapping) else row
    for value in entries:
        if isinstance(value, ClauseElement):
            yield value
        elif isinstance(value, QueryableAttribute):
            yield value.__clause_element__()


def _sql_children(node: ExternallyTraversible) -> Iterator[ExternallyTraversible]:
    yield from node.get_children()
    # SQLAlchemy does not expose the contents of these row batches as children.
    if isinstance(node, Insert):
        batches = node._multi_values
    elif isinstance(node, (Values, ScalarValues)):
        batches = node._data
    else:
        return
    for batch in batches:
        for row in batch:
            yield from _row_expressions(row)


def _sql_nodes(*roots: ExternallyTraversible) -> Iterator[ExternallyTraversible]:
    pending = list(roots)
    visited: set[ExternallyTraversible] = set()
    while pending:
        node = pending.pop()
        if node not in visited:
            visited.add(node)
            yield node
            pending.extend(_sql_children(node))


def _require_numeric_type_arguments(node: ColumnElement[Any] | TypeClause) -> None:
    sql_type = node.type
    while True:
        for name in ("length", "precision", "scale", "dimensions"):
            value = getattr(sql_type, name, None)
            if value is not None and type(value) is not int:
                raise RuntimeError("Numeric SQL type arguments must be integers")
        if not isinstance(sql_type, ARRAY):
            return
        sql_type = sql_type.item_type


def _require_structured_sql(nodes: tuple[ExternallyTraversible, ...]) -> None:
    mapped_tables = {mapper.local_table for mapper in Base.registry.mappers}
    for node in nodes:
        if (
            isinstance(node, (TextClause, Extract))
            or (isinstance(node, ColumnClause) and node.is_literal)
            or node.__visit_name__ in {"tstring", "tstring_text"}
        ):
            raise RuntimeError(
                "Textual SQL requires unscoped access. "
                "For count or exists, select a mapped column or use a bound literal."
            )
        if isinstance(node, (ColumnElement, TypeClause)):
            _require_numeric_type_arguments(node)
        table = getattr(node, "table", None)
        if (isinstance(node, TableClause) and node not in mapped_tables) or (
            isinstance(table, TableClause) and table not in mapped_tables
        ):
            raise RuntimeError("SQL on unmapped tables requires unscoped access")
        if isinstance(node, ColumnClause) and table is None:
            raise RuntimeError("Hand-built SQL columns require unscoped access")
        if any(
            getattr(node, attribute, ())
            for attribute in (
                "_prefixes",
                "_suffixes",
                "_hints",
                "_statement_hints",
            )
        ):
            raise RuntimeError(
                "SQL prefixes, suffixes and hints require unscoped access"
            )
        if any(
            isinstance(getattr(node, attribute, None), operators.custom_op)
            for attribute in ("operator", "modifier")
        ):
            raise RuntimeError("Custom SQL operators require unscoped access")
        names = (
            getattr(node, "name", None),
            getattr(node, "key", None),
            getattr(node, "schema", None),
            *getattr(node, "packagenames", ()),
        )
        if any(isinstance(name, quoted_name) and name.quote is False for name in names):
            raise RuntimeError("Explicitly unquoted SQL names require unscoped access")


@dataclass(frozen=True)
class VisibleRows:
    repository: "OwnedRepository[Any]"
    extra: tuple[ColumnElement[bool], ...]


def _require_visible_tables(
    statement: ClauseElement, allowed: tuple[ClauseElement, ...]
) -> None:
    owned_tables = _owned_tables()
    allowed_sources = set(allowed)
    visited: set[ExternallyTraversible] = set(allowed_sources)
    pending: list[ExternallyTraversible] = [statement]
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        table = getattr(node, "table", None)
        if node in owned_tables or (
            table in owned_tables and table not in allowed_sources
        ):
            raise RuntimeError("Composed read references an unscoped owned table")
        visited.add(node)
        pending.extend(_sql_children(node))


async def read_from_visible[*Columns](
    session: AsyncSession,
    build: Callable[..., Select[*Columns]],
    *sources: VisibleRows,
) -> Result[*Columns]:
    """Execute a read derived from scoped rows without exposing a marked statement."""
    if not sources or any(
        source.repository.session is not session for source in sources
    ):
        raise RuntimeError("Composed read requires scoped sources from this session")
    subqueries = []
    for source in sources:
        repository = source.repository
        query = repository._select_visible(*source.extra)
        _require_visible_tables(query, (inspect(repository.model).local_table,))
        subqueries.append(query.subquery())
    statement = build(*subqueries)
    _require_visible_tables(statement, tuple(subqueries))
    return await session.execute(statement.execution_options(owner_scope=True))


@event.listens_for(Session, "do_orm_execute")
def require_owner_scope(state: ORMExecuteState) -> None:
    """Check structured statements and ownership before session execution.

    Repository predicates and ORM loader criteria are trusted caller code. This
    listener does not police raw connections, detached state or custom compiler
    hooks, including custom types and database functions that interpret SQL text.
    Legacy bulk APIs are barred in application source by the boundary tests.
    """
    if _scope_bypass.get() is not None:
        return
    statement = state.statement
    if not isinstance(statement, ClauseElement):
        raise RuntimeError("SQL statements must be structured SQLAlchemy expressions")
    if isinstance(statement, ExecutableDDLElement):
        raise RuntimeError("SQL schema statements require unscoped access")
    parameters = state.parameters
    rows = (parameters,) if isinstance(parameters, Mapping) else parameters or ()
    parameter_expressions = (value for row in rows for value in _row_expressions(row))
    nodes = tuple(_sql_nodes(statement, *parameter_expressions))
    _require_structured_sql(nodes)
    if state.execution_options.get("owner_scope") is True:
        if isinstance(statement, (Insert, Update)) and any(
            isinstance(node, SelectBase) for node in nodes
        ):
            raise RuntimeError("Repository writes cannot contain sub-selects")
        return
    if (
        state.is_relationship_load
        or state.is_column_load
        or not (
            state.is_select or state.is_insert or state.is_update or state.is_delete
        )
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
        statement = self._select_visible(self.model.id == identifier)
        if for_update:
            statement = statement.with_for_update().execution_options(
                populate_existing=True
            )
        row = await self.session.scalar(statement.execution_options(owner_scope=True))
        if row is None:
            raise AppError("not_found", 404)
        return row

    def _select_visible(self, *extra: ColumnElement[bool]) -> Select[Model]:
        return select(self.model).where(*self.filters, *extra)

    def visible_rows(self, *extra: ColumnElement[bool]) -> VisibleRows:
        return VisibleRows(self, extra)

    async def create_many(
        self,
        rows: Sequence[dict[str, object]],
        *,
        options: tuple[ORMOption, ...] = (),
    ) -> list[Model]:
        if not rows:
            return []
        # Correlate returned rows by ID so SQLite can use multi-row RETURNING.
        generated = iter(ordered_uuids(sum(row.get("id") is None for row in rows)))
        times = batch_created_times(len(rows))
        ids: list[UUID] = []
        values: list[dict[str, object]] = []
        for row, timestamp in zip(rows, times, strict=True):
            identifier = row.get("id")
            if identifier is None:
                identifier = next(generated)
            if not isinstance(identifier, UUID):
                raise ValueError("An owned record requires a UUID")
            ids.append(identifier)
            created_at = row.get("created_at")
            values.append(
                {
                    **row,
                    "id": identifier,
                    "owner_id": self.owner_id,
                    "created_at": timestamp if created_at is None else created_at,
                }
            )
        result = await self.session.scalars(
            insert(self.model).returning(self.model).options(*options),
            values,
            execution_options={"owner_scope": True, "render_nulls": True},
        )
        by_id = {row.id: row for row in result}
        return [by_id[identifier] for identifier in ids]

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int | None = 50,
        extra: tuple[ColumnElement[bool], ...] = (),
        newest_first: bool = False,
        order_by: tuple[OrderByRole, ...] = (),
        options: tuple[ORMOption, ...] = (),
    ) -> list[Model]:
        created_at, identifier = self.model.created_at, self.model.id
        order = (
            (created_at.desc(), identifier.desc())
            if newest_first
            else (created_at.asc(), identifier.asc())
        )
        rows = await self.session.scalars(
            self._select_visible(*extra)
            .options(*options)
            .order_by(*(order_by or order))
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

    async def update_many(self, identifiers: Iterable[UUID], **values: object) -> None:
        if "owner_id" in values or "id" in values:
            raise ValueError("An owned record's identity is immutable")
        if not values:
            return
        ids = list(dict.fromkeys(identifiers))
        for start in range(0, len(ids), _MAX_WRITE_IDS):
            batch = ids[start : start + _MAX_WRITE_IDS]
            result = await self.session.scalars(
                update(self.model)
                .where(*self.filters, self.model.id.in_(batch))
                .values(**values)
                .returning(self.model)
                .execution_options(
                    owner_scope=True,
                    populate_existing=True,
                    # RETURNING refreshes exactly the written rows without the
                    # ORM's additional synchronization query.
                    synchronize_session=False,
                )
            )
            if len(result.all()) != len(batch):
                raise AppError("not_found", 404)

    async def delete_rows(self, where: ColumnElement[bool]) -> None:
        await self.session.execute(
            delete(self.model)
            .where(*self.filters, where)
            .execution_options(owner_scope=True)
        )
