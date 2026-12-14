from dataclasses import dataclass, field
from enum import IntEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.ai.payer import Quote
from app.ai.types import Tier
from app.core.user_text import UserText
from app.services.entity_data import StrictFields
from app.services.scene_data import (
    ContextCut,
    Digest,
    DraftRevision,
    SceneContextManifest,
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
    payer: str | None = Field(default=None, exclude=True)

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


class ContextSize(StrictFields):
    context_size: Size
    context_digest: Digest
    available: bool
    common_characters: int
    limit: int
    common_blocks: list[ContextBlockSize]
    per_call_characters: list[int]
    cut_details: list[ContextCut]
    pov_shortened: bool


class ContextSizePreview(ContextSize):
    estimate: SceneCostEstimate | None = None


class PayerContextSize(ContextSize):
    quote: Quote | None = Field(default=None, exclude_if=lambda value: value is None)


class PayerContextPreview(StrictFields):
    selected_size: Size
    sizes: list[PayerContextSize]
    calls: int
    output_cap_tokens: int
    active_runs: int
    includes_earlier_reveals: bool
    quote: Quote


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


class StandardBlock(IntEnum):
    PROJECT_RULES = 1
    STYLE = 2
    OUTLINE = 3
    CAST = 4
    EARLIER_TEXT = 5
    SURROUNDINGS = 6
    NEXT_TEXT = 7
    SCENE = 8


@dataclass(frozen=True)
class ClosingBlock:
    content: str = field(repr=False)
    counts_toward_limit: bool = True


@dataclass(frozen=True)
class SceneContextRead:
    system: str = field(repr=False)
    blocks: tuple[StandardBlock, ...]
    closing: tuple[ClosingBlock, ...] = ()
    # Count blocks after the system text. Zero marks the system text alone.
    cache_prefix_blocks: int | None = None
    context_size: Size | None = None
    earlier_scene_ids: tuple[UUID, ...] = ()
    target_length: SceneLength | None = None
    reference_labels: bool = False

    def __post_init__(self) -> None:
        if len(set(self.blocks)) != len(self.blocks):
            raise ValueError("Standard context blocks must be unique")
        if self.cache_prefix_blocks is not None and not (
            0 <= self.cache_prefix_blocks <= len(self.blocks) + len(self.closing)
        ):
            raise ValueError("Cache boundary is outside the context")
        if len(self.earlier_scene_ids) > 3 or len(set(self.earlier_scene_ids)) != len(
            self.earlier_scene_ids
        ):
            raise ValueError("Choose up to three distinct earlier scenes")
        if self.earlier_scene_ids and StandardBlock.EARLIER_TEXT not in self.blocks:
            raise ValueError("Earlier scene picks require the earlier text block")


class ContextReference(StrictFields):
    kind: Literal["rule", "card", "node", "scene", "version"]
    id: UUID
    # Rules have no revision field. Text references use the version number.
    revision: int | None


class ReaderContextManifest(SceneContextManifest):
    references: dict[str, ContextReference] = Field(default_factory=dict)


@dataclass(frozen=True)
class SceneContext:
    blocks: tuple[ContextBlock, ...] = field(repr=False)
    preview: ContextSizePreview
    manifest: ReaderContextManifest
