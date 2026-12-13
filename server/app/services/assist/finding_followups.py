from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.user_text import UserText
from app.db.models import AssistItem, OutlineNode, Project, ProjectRule
from app.services.assist.tools import Fields, OutlineFinding
from app.services.outline import OutlineStore
from app.services.outline_data import OutlineCreate, Placement
from app.services.project_data import ProjectRuleCreate
from app.services.projects import ProjectChildRepository

type TrimmedText = Annotated[UserText, StringConstraints(strip_whitespace=True)]
type FindingGapKind = Literal["gap"]
type FindingRuleKind = Literal["rule"]


class FindingGapPlacement(Placement):
    pass


class FindingGap(Fields):
    kind: FindingGapKind
    text: Annotated[TrimmedText, Field(min_length=1, max_length=200)]
    placement: FindingGapPlacement


class FindingRule(Fields):
    kind: FindingRuleKind
    text: Annotated[TrimmedText, Field(min_length=1, max_length=500)]


type FindingFollowup = Annotated[FindingGap | FindingRule, Field(discriminator="kind")]


async def apply_finding_followup(
    session: AsyncSession,
    project: Project,
    item: AssistItem,
    followup: FindingFollowup,
) -> dict[str, bool]:
    if item.kind != "finding":
        raise AppError("assist.not_adoptable", 409)
    if followup.kind == "rule":
        if item.finding_rule_created:
            return {}
        finding = OutlineFinding.model_validate(item.content)
        rule = ProjectRuleCreate(
            text=followup.text,
            applies_to=(
                finding.check
                if finding.check
                in ("logic", "setting", "knowledge", "motive", "providence")
                else None
            ),
        )
        rules = ProjectChildRepository(
            session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
        )
        await rules.create(**rule.model_dump())
        return {"finding_rule_created": True}
    if item.finding_gap_created:
        return {}

    finding = OutlineFinding.model_validate(item.content)
    nodes = ProjectChildRepository(
        session, OutlineNode, project, OutlineNode.deleted_at.is_(None)
    )
    live = {
        str(node.id): node
        for node in await nodes.list(
            extra=(
                OutlineNode.id.in_([UUID(ref) for ref in finding.node_ids]),
                OutlineNode.position.is_not(None),
            )
        )
    }
    candidates = [live[ref] for ref in finding.node_ids if ref in live]
    if not candidates:
        raise AppError("assist.anchor_changed", 409)
    first = candidates[0]
    before: UUID | None = first.id
    after: UUID | None = None
    if len(candidates) == 2 and candidates[1].parent_id == first.parent_id:
        before = None
        after = min(candidates, key=lambda node: node.position or 0).id
    placement = FindingGapPlacement(
        parent_id=first.parent_id, before_id=before, after_id=after
    )
    if placement != followup.placement:
        raise AppError("assist.anchor_changed", 409)
    await OutlineStore(session, project, locked=True).create(
        OutlineCreate(
            title=followup.text,
            body=finding.problem,
            state="open",
            parent_id=first.parent_id,
            before_id=before,
            after_id=after,
        )
    )
    return {"finding_gap_created": True}
