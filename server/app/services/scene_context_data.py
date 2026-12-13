from dataclasses import dataclass, field
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.ai.types import Tier
from app.core.user_text import UserText
from app.services.entity_data import StrictFields
from app.services.scene_data import (
    ContextCut,
    Digest,
    DraftRevision,
    SceneLength,
    Size,
    VersionFormat,
)

type SceneTool = Literal[
    "scene_approaches", "scene_write", "scene_revise", "scene_continue"
]
type SceneRunTool = SceneTool | Literal["screenplay_adapt"]
type EstimateSource = Literal["scene_calls", "outline_runs"]
type ScenePricingStatus = Literal["priced", "missing_price", "no_usable_key"]

SCENE_RUN_TOOLS: dict[str, tuple[Tier, str]] = {
    "scene_approaches": ("fast", "scene.approaches"),
    "scene_write": ("strong", "scene.writer"),
    "scene_revise": ("strong", "scene.writer"),
    "scene_continue": ("strong", "scene.writer"),
    "screenplay_adapt": ("strong", "screenplay.writer"),
}


def scene_profile(
    tool: SceneRunTool, format: VersionFormat = "prose"
) -> tuple[Tier, str]:
    return SCENE_RUN_TOOLS["screenplay_adapt" if format == "screenplay" else tool]


class ContextRequest(StrictFields):
    tool: SceneTool
    format: VersionFormat = "prose"
    context_size: Size | None = None
    target_length: SceneLength | None = None
    earlier_scene_ids: list[UUID] = Field(default_factory=list, max_length=3)
    author_note: Annotated[UserText, Field(max_length=1000)] | None = None
    approach_item_ids: list[UUID] = Field(default_factory=list, max_length=3)
    direction: Annotated[UserText, Field(min_length=1, max_length=1000)] | None = None
    instruction: Annotated[UserText, Field(min_length=1, max_length=2000)] | None = None
    base_version_id: UUID | None = None
    draft_revision: DraftRevision | None = None

    @model_validator(mode="after")
    def tool_input(self) -> Self:
        if self.format == "screenplay" and self.tool != "scene_revise":
            raise ValueError("Only revision accepts the screenplay format")
        base_count = sum(
            value is not None for value in (self.base_version_id, self.draft_revision)
        )
        write_count = bool(self.approach_item_ids) + (self.direction is not None)
        match self.tool:
            case "scene_approaches":
                valid = not (base_count or write_count or self.instruction is not None)
            case "scene_write":
                valid = write_count == 1 and not (
                    base_count
                    or self.instruction is not None
                    or self.author_note is not None
                )
            case _:
                valid = base_count == 1 and not (
                    write_count or self.author_note is not None
                )
                if self.tool == "scene_revise":
                    valid = valid and self.instruction is not None
        if not valid or (self.instruction is not None and not self.instruction.strip()):
            raise ValueError("Context inputs do not match the scene tool")
        if len(set(self.approach_item_ids)) != len(self.approach_item_ids):
            raise ValueError("Approach ids must be unique")
        if len(set(self.earlier_scene_ids)) != len(self.earlier_scene_ids):
            raise ValueError("Earlier scene ids must be unique")
        return self


class ContextBlockSize(StrictFields):
    block: int
    characters: int
    cache: bool


class SceneCostEstimate(StrictFields):
    source: EstimateSource
    low_usd: str
    high_usd: str
    measured_calls: int


class ContextSizePreview(StrictFields):
    context_size: Size
    context_digest: Digest
    available: bool
    common_characters: int
    limit: int
    common_blocks: list[ContextBlockSize]
    per_call_characters: list[int]
    cut_details: list[ContextCut]
    pov_shortened: bool
    estimate: SceneCostEstimate | None = None


class ContextPreview(StrictFields):
    selected_size: Size
    sizes: list[ContextSizePreview]
    calls: int
    output_cap_tokens: int
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int
    active_runs: int
    budget_unreliable: bool
    price_unavailable: bool
    pricing_status: ScenePricingStatus
    budget_every_run: bool
    budget_usd: str
    includes_earlier_reveals: bool


@dataclass(frozen=True)
class ContextBlock:
    number: int
    content: str = field(repr=False)
    cache: bool = False
