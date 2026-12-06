from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.services.entity_data import invalid_field

type Title = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
type Body = Annotated[str, Field(max_length=4000, pattern=r"^[^\x00]*$")]
type Purpose = Annotated[str, Field(max_length=1000, pattern=r"^[^\x00]*$")]
type State = Literal["fixed", "rough", "open"]


def unique_entities(ids: list[UUID]) -> list[UUID]:
    if len(ids) != len(set(ids)):
        raise ValueError("Entity IDs must be unique")
    return ids


type EntityIds = Annotated[
    list[UUID], Field(max_length=30), AfterValidator(unique_entities)
]

MAX_DEPTH = 4
MAX_BULK_NODES = 200
PLACEMENT_FIELDS = {"parent_id", "after_id", "before_id"}


class OutlineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Placement(OutlineInput):
    parent_id: UUID | None = None
    after_id: UUID | None = None
    before_id: UUID | None = None

    @model_validator(mode="after")
    def one_anchor(self) -> Self:
        if self.after_id is not None and self.before_id is not None:
            raise invalid_field("body.before_id", "outline_placement_conflict")
        return self


class NodeFields(OutlineInput):
    title: Title
    body: Body | None = None
    purpose: Purpose | None = None
    state: State = "rough"
    pinned: bool = False
    entity_ids: EntityIds = Field(default_factory=list)


class OutlineCreate(NodeFields, Placement):
    unplaced: bool = False

    @model_validator(mode="after")
    def exclusive_placement(self) -> Self:
        if self.unplaced and self.model_fields_set & PLACEMENT_FIELDS:
            raise invalid_field("body.unplaced", "outline_placement_conflict")
        return self


class OutlinePatch(OutlineInput):
    title: Title | None = None
    body: Body | None = None
    purpose: Purpose | None = None
    state: State | None = None
    pinned: bool | None = None
    entity_ids: EntityIds | None = None

    @model_validator(mode="after")
    def required_values(self) -> Self:
        for field in ("title", "state", "pinned", "entity_ids"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise invalid_field(f"body.{field}", "null_not_allowed")
        return self


class OutlineMove(Placement):
    unplace: bool = False

    @model_validator(mode="after")
    def require_placement(self) -> Self:
        if self.unplace:
            if self.model_fields_set & PLACEMENT_FIELDS:
                raise invalid_field("body.unplace", "outline_placement_conflict")
        elif "parent_id" not in self.model_fields_set:
            raise invalid_field("body.parent_id", "missing")
        return self


class BulkNode(NodeFields):
    children: list["BulkNode"] = Field(default_factory=list, max_length=MAX_BULK_NODES)


class OutlineBulk(Placement):
    nodes: list[BulkNode] = Field(min_length=1, max_length=MAX_BULK_NODES)

    @model_validator(mode="after")
    def limit_total(self) -> Self:
        pending = self.nodes.copy()
        count = 0
        while pending:
            node = pending.pop()
            count += 1
            if count > MAX_BULK_NODES:
                raise invalid_field("body.nodes", "too_long")
            pending.extend(node.children)
        return self
