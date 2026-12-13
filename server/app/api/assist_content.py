from uuid import UUID

from pydantic import BaseModel, Field
from pydantic.json_schema import models_json_schema

from app.api.entities import EntitySnapshot
from app.services.assist.adoption import LocalCard
from app.services.assist.arrange import Ordering
from app.services.assist.tools import (
    Answer,
    Figure,
    FigureTie,
    FleshOutOption,
    GapReading,
    JustifyOption,
    Option,
    OutlineFinding,
    ProposedNode,
)
from app.services.outline_data import Body, Purpose, State, Title
from app.services.scene_generation import SceneApproach, SceneWriteRemarks


class ResolvedProposal(ProposedNode):
    entity_ids: list[UUID]


class ResolvedFigureProposal(ProposedNode):
    entity_ids: list[UUID | LocalCard]


class OptionContent(Option):
    nodes: list[ResolvedProposal] = Field(min_length=1, max_length=30)


class FleshOutContent(FleshOutOption):
    nodes: list[ResolvedProposal] = Field(min_length=3, max_length=7)


class JustifyContent(JustifyOption):
    nodes: list[ResolvedProposal] = Field(min_length=1, max_length=30)


class FigureTieContent(FigureTie):
    written: bool = False


class FigureContent(Figure):
    nodes: list[ResolvedFigureProposal] = Field(min_length=2, max_length=4)
    cards: list[EntitySnapshot]
    ties: list[FigureTieContent]
    tie_targets: list[UUID | None] | None = Field(
        default=None,
        description="Stored match IDs. Run responses report the write status.",
    )


class FindingContent(OutlineFinding):
    # A finding remains visible after all referenced nodes are deleted.
    node_ids: list[str] = Field(max_length=2)


class ImportedNode(BaseModel):
    title: Title
    body: Body | None
    purpose: Purpose | None
    state: State
    pinned: bool
    entity_ids: list[UUID]
    children: list["ImportedNode"]


class ImportedOutlineContent(BaseModel):
    nodes: list[ImportedNode]


CONTENT_MODELS = (
    Answer,
    OptionContent,
    JustifyContent,
    GapReading,
    FigureContent,
    FindingContent,
    FleshOutContent,
    Ordering,
    ImportedOutlineContent,
    SceneApproach,
    SceneWriteRemarks,
)


def publish_assist_content(document: dict[str, object]) -> None:
    # Stored item content can be erased or come from older runs. Publish the
    # known shapes without applying model validation to the stored JSON.
    _, schema = models_json_schema(
        [(model, "serialization") for model in CONTENT_MODELS],
        ref_template="#/components/schemas/{model}",
    )
    components = document.setdefault("components", {})
    assert isinstance(components, dict)
    schemas = components.setdefault("schemas", {})
    for name, definition in schema.get("$defs", {}).items():
        schemas.setdefault(name, definition)
