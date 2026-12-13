from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.db.models import AssistAdoption

type Revision = Annotated[int, Field(ge=1)]


class Effect(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Created(Effect):
    id: UUID
    revision: Revision


class Location(Effect):
    parent_id: UUID | None
    position: int | None


class NodeCreated(Created):
    location: Location | None = None


class AnchorFixed(Effect):
    node_id: UUID
    changed: Literal[True] = True
    state_before: Literal["open", "rough"]
    effective_revision_before: Revision
    revision_after: Revision


class AnchorAlreadyFixed(Effect):
    node_id: UUID
    changed: Literal[False] = False
    revision_after: Revision | None = None


class GapReplaced(Effect):
    node_id: UUID
    parent_id: UUID | None
    previous_sibling_id: UUID | None
    next_sibling_id: UUID | None


class PiecePlaced(Effect):
    node_id: UUID
    effective_revision_before: Revision
    revision_after: Revision
    unplaced_order_before: int | None
    location: Location | None = None


class AdoptionEffects(Effect):
    schema_version: Literal[1, 2] = 1
    nodes_created: list[NodeCreated] = Field(default_factory=list)
    cards_created: list[Created] = Field(default_factory=list)
    anchor_fix: (
        Annotated[AnchorFixed | AnchorAlreadyFixed, Field(discriminator="changed")]
        | None
    ) = None
    gap_replaced: GapReplaced | None = None
    pieces_placed: list[PiecePlaced] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_version(self) -> Self:
        if self.schema_version == 1 and (
            any("location" in node.model_fields_set for node in self.nodes_created)
            or any("location" in piece.model_fields_set for piece in self.pieces_placed)
            or (
                isinstance(self.anchor_fix, AnchorAlreadyFixed)
                and "revision_after" in self.anchor_fix.model_fields_set
            )
        ):
            raise ValueError("Version 1 adoption effects contain version 2 fields")
        return self


def project_adoptions(
    session: AsyncSession, owner_id: UUID, project_id: UUID
) -> OwnedRepository[AssistAdoption]:
    return OwnedRepository(
        session, AssistAdoption, owner_id, AssistAdoption.project_id == project_id
    )


def already_adopted(adoption: AssistAdoption) -> AppError:
    return AppError("assist.already_adopted", 409, {"adoption_id": str(adoption.id)})
