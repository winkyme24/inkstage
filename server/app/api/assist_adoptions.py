from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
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
from app.db.session import SessionDependency
from app.services.assist.adoption_records import (
    AdoptionEffects,
    GapReplaced,
    project_adoptions,
)
from app.services.assist.runs import project_runs
from app.services.assist.tools import ToolCode
from app.services.projects import ProjectChildRepository, project_repository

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


class EffectIds(BaseModel):
    nodes_created: list[UUID]
    cards_created: list[UUID]
    pieces_placed: list[UUID]
    anchor_id: UUID | None
    gap_replaced: GapReplaced | None


class AdoptionDetail(AdoptionEntry):
    effects: EffectIds


async def visible_run_ids(
    session: AsyncSession, project: Project, rows: list[AssistAdoption]
) -> dict[UUID, UUID]:
    if not rows:
        return {}
    items = await ProjectChildRepository(
        session, AssistItem, project, AssistItem.id.in_({row.item_id for row in rows})
    ).list(limit=None)
    runs = await project_runs(session, project.owner_id, project.id).list(
        limit=None, extra=(AssistRun.id.in_({item.run_id for item in items}),)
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
        for identifier in (*created, *placed, anchor_id, *gap_place)
        if identifier is not None
    }
    live = OutlineNode.deleted_at.is_(None) & OutlineNode.id.in_(referenced)
    # The gap is a tombstone from the moment the record is created.
    scope = or_(live, OutlineNode.id == gap.node_id) if gap is not None else live
    nodes = await ProjectChildRepository(session, OutlineNode, project, scope).list(
        limit=None
    )
    visible = {node.id for node in nodes if node.deleted_at is None}
    cards = [card.id for card in effects.cards_created]
    found = await ProjectChildRepository(
        session, Entity, project, Entity.deleted_at.is_(None) & Entity.id.in_(cards)
    ).list(limit=None)
    visible_cards = {card.id for card in found}
    return EffectIds(
        nodes_created=[identifier for identifier in created if identifier in visible],
        cards_created=[
            identifier for identifier in cards if identifier in visible_cards
        ],
        pieces_placed=[identifier for identifier in placed if identifier in visible],
        anchor_id=anchor_id if anchor_id in visible else None,
        gap_replaced=GapReplaced(
            node_id=gap.node_id,
            parent_id=gap.parent_id if gap.parent_id in visible else None,
            previous_sibling_id=gap.previous_sibling_id
            if gap.previous_sibling_id in visible
            else None,
            next_sibling_id=gap.next_sibling_id
            if gap.next_sibling_id in visible
            else None,
        )
        if gap is not None and any(node.id == gap.node_id for node in nodes)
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


@router.get("/{adoption_id}")
async def show_adoption(
    project_id: UUID, adoption_id: UUID, user: CurrentUser, session: SessionDependency
) -> AdoptionDetail:
    project = await project_repository(session, user.id).get(project_id)
    row = await project_adoptions(session, user.id, project_id).get(adoption_id)
    effects = AdoptionEffects.model_validate(row.effects)
    run_ids = await visible_run_ids(session, project, [row])
    entry = AdoptionEntry.from_record(row, effects, run_ids.get(row.item_id))
    return AdoptionDetail(
        **entry.model_dump(), effects=await effect_ids(session, project, effects)
    )
