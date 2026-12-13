from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from sqlalchemy.sql.elements import ColumnElement

from app.core.auth import CurrentUser
from app.db.models import (
    AssistAdoption,
    AssistItem,
    AssistRun,
    Entity,
    OutlineNode,
    Project,
)
from app.db.session import SessionDependency, WriteSessions
from app.services.assist.adoption_records import (
    AdoptionEffects,
    project_adoptions,
)
from app.services.assist.adoption_undo import (
    EffectStatus,
    GapParent,
    History,
    StoredUndoReport,
    UndoPreview,
    UndoReport,
    UndoRequest,
    gap_parent,
    plan_undo,
    undo_adoption,
)
from app.services.assist.runs import project_runs
from app.services.assist.tools import ToolCode
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)

router = APIRouter(prefix="/api/projects/{project_id}/assist/adoptions")


class AdoptionEntry(BaseModel):
    id: UUID
    item_id: UUID
    run_id: UUID | None
    tool: ToolCode
    created_at: datetime
    undone_at: datetime | None
    nodes_created: int
    cards_created: int
    pieces_placed: int
    anchor_fixed: int
    gap_replaced: int

    @classmethod
    def from_record(
        cls, row: AssistAdoption, effects: AdoptionEffects, run_id: UUID | None
    ) -> "AdoptionEntry":
        return cls(
            id=row.id,
            item_id=row.item_id,
            run_id=run_id,
            tool=cast(ToolCode, row.tool),
            created_at=row.created_at,
            undone_at=row.undone_at,
            nodes_created=len(effects.nodes_created),
            cards_created=len(effects.cards_created),
            pieces_placed=len(effects.pieces_placed),
            anchor_fixed=int(
                effects.anchor_fix is not None and effects.anchor_fix.changed
            ),
            gap_replaced=int(effects.gap_replaced is not None),
        )


class GapDetail(BaseModel):
    node_id: UUID
    parent_id: UUID | None
    parent_status: GapParent
    previous_sibling_id: UUID | None
    previous_sibling_status: EffectStatus | None
    next_sibling_id: UUID | None
    next_sibling_status: EffectStatus | None


class EffectIds(BaseModel):
    nodes_created: list[UUID]
    cards_created: list[UUID]
    pieces_placed: list[UUID]
    anchor_id: UUID | None
    gap_replaced: GapDetail | None
    names: dict[UUID, str]


class AdoptionDetail(AdoptionEntry):
    effects: EffectIds
    preview: UndoPreview | None
    report: UndoReport | None


async def visible_run_ids(
    session: AsyncSession, project: Project, rows: list[AssistAdoption]
) -> dict[UUID, UUID]:
    if not rows:
        return {}
    items = await ProjectChildRepository(
        session, AssistItem, project, AssistItem.id.in_({row.item_id for row in rows})
    ).list(
        limit=None,
        options=(load_only(AssistItem.id, AssistItem.run_id, raiseload=True),),
    )
    runs = await project_runs(session, project.owner_id, project.id).list(
        limit=None,
        extra=(AssistRun.id.in_({item.run_id for item in items}),),
        options=(load_only(AssistRun.id, raiseload=True),),
    )
    visible = {run.id for run in runs}
    return {item.id: item.run_id for item in items if item.run_id in visible}


async def effect_ids(
    session: AsyncSession, project: Project, effects: AdoptionEffects
) -> EffectIds:
    created = [node.id for node in effects.nodes_created]
    placed = [piece.node_id for piece in effects.pieces_placed]
    anchor_id = effects.anchor_fix.node_id if effects.anchor_fix is not None else None
    gap = effects.gap_replaced
    gap_place = (
        (gap.parent_id, gap.previous_sibling_id, gap.next_sibling_id)
        if gap is not None
        else ()
    )
    referenced = {
        identifier
        for identifier in (
            *created,
            *placed,
            anchor_id,
            *gap_place,
            gap.node_id if gap else None,
        )
        if identifier is not None
    }
    # Resolve the gap's ancestors too so its current depth can be reported.
    scope = OutlineNode.id.in_(referenced) | OutlineNode.deleted_at.is_(None)
    rows = await ProjectChildRepository(session, OutlineNode, project, scope).list(
        limit=None,
        options=(
            load_only(
                OutlineNode.id,
                OutlineNode.title,
                OutlineNode.deleted_at,
                OutlineNode.parent_id,
                OutlineNode.position,
                raiseload=True,
            ),
        ),
    )
    nodes = {node.id: node for node in rows}
    live = {node.id: node for node in rows if node.deleted_at is None}
    cards = [card.id for card in effects.cards_created]
    found = await ProjectChildRepository(
        session, Entity, project, Entity.id.in_(cards)
    ).list(limit=None, options=(load_only(Entity.id, Entity.name, raiseload=True),))
    visible_cards = {card.id for card in found}

    def sibling_status(
        sibling_id: UUID | None, parent_id: UUID | None
    ) -> EffectStatus | None:
        if sibling_id not in nodes:
            return None
        sibling = live.get(sibling_id)
        if sibling is None:
            return "gone"
        if sibling.parent_id != parent_id or sibling.position is None:
            return "changed"
        return "untouched"

    return EffectIds(
        names={
            **{node.id: node.title for node in rows if node.id in referenced},
            **{card.id: card.name for card in found},
        },
        nodes_created=[identifier for identifier in created if identifier in nodes],
        cards_created=[
            identifier for identifier in cards if identifier in visible_cards
        ],
        pieces_placed=[identifier for identifier in placed if identifier in nodes],
        anchor_id=anchor_id if anchor_id in nodes else None,
        gap_replaced=GapDetail(
            node_id=gap.node_id,
            parent_id=gap.parent_id if gap.parent_id in nodes else None,
            parent_status=gap_parent(gap.parent_id, live),
            previous_sibling_id=gap.previous_sibling_id
            if gap.previous_sibling_id in nodes
            else None,
            previous_sibling_status=sibling_status(
                gap.previous_sibling_id, gap.parent_id
            ),
            next_sibling_id=gap.next_sibling_id
            if gap.next_sibling_id in nodes
            else None,
            next_sibling_status=sibling_status(gap.next_sibling_id, gap.parent_id),
        )
        if gap is not None and gap.node_id in nodes
        else None,
    )


@router.get("")
async def list_adoptions(
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
    active: bool | None = None,
    item_id: UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AdoptionEntry]:
    project = await project_repository(session, user.id).get(project_id)
    filters: list[ColumnElement[bool]] = []
    if active is not None:
        filters.append(
            AssistAdoption.undone_at.is_(None)
            if active
            else AssistAdoption.undone_at.is_not(None)
        )
    if item_id is not None:
        filters.append(AssistAdoption.item_id == item_id)
    rows = await project_adoptions(session, user.id, project_id).list(
        limit=limit, offset=offset, newest_first=True, extra=tuple(filters)
    )
    run_ids = await visible_run_ids(session, project, rows)
    return [
        AdoptionEntry.from_record(
            row, AdoptionEffects.model_validate(row.effects), run_ids.get(row.item_id)
        )
        for row in rows
    ]


async def adoption_detail(
    session: AsyncSession, project: Project, adoption_id: UUID
) -> AdoptionDetail:
    row = await project_adoptions(session, project.owner_id, project.id).get(
        adoption_id
    )
    effects = AdoptionEffects.model_validate(row.effects)
    run_ids = await visible_run_ids(session, project, [row])
    entry = AdoptionEntry.from_record(row, effects, run_ids.get(row.item_id))
    preview = (
        (await plan_undo(session, project, History(row, effects))).preview
        if row.undone_at is None
        else None
    )
    return AdoptionDetail(
        **entry.model_dump(),
        effects=await effect_ids(session, project, effects),
        preview=preview,
        report=StoredUndoReport.model_validate(row.undo_report)
        if row.undo_report is not None
        else None,
    )


@router.get("/{adoption_id}")
async def show_adoption(
    project_id: UUID,
    adoption_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> AdoptionDetail:
    if session.get_bind().dialect.name == "sqlite":
        # The read transaction already provides a consistent WAL snapshot.
        project = await project_repository(session, user.id).get(project_id)
        return await adoption_detail(session, project, adoption_id)
    await session.commit()
    factory: WriteSessions = request.app.state.write_session_factory
    async with project_writer(factory, user.id, project_id) as (reader, project):
        return await adoption_detail(reader, project, adoption_id)


@router.post("/{adoption_id}/undo")
async def undo(
    project_id: UUID,
    adoption_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    data: UndoRequest | None = None,
) -> UndoReport:
    await session.commit()
    factory: WriteSessions = request.app.state.write_session_factory
    async with project_writer(factory, user.id, project_id) as (writer, project):
        return await undo_adoption(writer, project, adoption_id, data or UndoRequest())
