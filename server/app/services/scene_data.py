from hashlib import sha256
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from app.core.user_text import UserText
from app.services.entity_data import StrictFields

type SceneTitle = Annotated[UserText, Field(min_length=1, max_length=200)]
type SceneLength = Annotated[StrictInt, Field(ge=1, le=8000)]
type ScenePosition = Annotated[StrictInt, Field(ge=1, le=2**63 - 1)]
type SceneBudget = Annotated[StrictInt, Field(ge=0, le=2**63 - 1)]
type VersionFormat = Literal["prose", "screenplay"]
VERSION_FORMATS: tuple[VersionFormat, ...] = ("prose", "screenplay")
type Origin = Literal["generated", "author", "edited", "mixed", "imported"]
type DraftOrigin = Literal["author", "edited", "mixed"]
type DraftMoment = Literal["kept", "chosen", "before_replace", "conflict", "base"]
type SavedAs = Literal[
    "generated", "kept", "chosen", "before_replace", "conflict", "base", "imported"
]
type Flavour = Literal["expected", "surprise"]
type Stop = Literal["max_tokens", "cancelled", "failed", "interrupted"]
type SceneNote = Annotated[UserText, Field(max_length=200)]
type SceneStatus = Literal["idea", "draft"]
type DraftRevision = Annotated[StrictInt, Field(ge=0, le=2**31 - 1)]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Size = Literal["standard", "wide"]
PROSE_LIMIT = 30_000
type ProseText = Annotated[UserText, Field(max_length=PROSE_LIMIT)]
type ContextCutKind = Literal[
    "style_notes",
    "style_samples",
    "outline",
    "cast",
    "earlier_text",
    "picked_text",
    "surroundings",
    "next_text",
    "reveal_lines",
]


class ContextCut(StrictFields):
    kind: ContextCutKind
    ids: list[UUID] = Field(default_factory=list)
    omitted: int = 0
    shortened: int = 0
    removed_characters: dict[UUID, int] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )


def hash_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def draft_origin(parent_count: int, has_model_parent: bool) -> DraftOrigin:
    if not has_model_parent:
        return "author"
    return "edited" if parent_count == 1 else "mixed"


class SceneBrief(StrictFields):
    schema_version: Literal[1] = 1
    notes: UserText = ""
    pov_id: UUID | None = None
    target_length: SceneLength | None = None
    reveals: Annotated[UserText, Field(max_length=500, pattern=r"^[^\r\n]*$")] = ""
    extra_card_ids: list[UUID] = Field(default_factory=list)


class CastEntry(StrictFields):
    character_id: UUID
    note: UserText | None = None


class ScenePlan(StrictFields):
    title: SceneTitle
    place_id: UUID | None = None
    brief: SceneBrief = Field(default_factory=SceneBrief)
    cast: list[CastEntry] = Field(default_factory=list)
    outline_node_ids: list[UUID] = Field(default_factory=list)


class MissingSceneCards(StrictFields):
    place_id: UUID | None
    pov_id: UUID | None
    cast: list[UUID]
    extra_card_ids: list[UUID]


class ScenePlanPatch(StrictFields):
    title: SceneTitle | None = None
    place_id: UUID | None = None
    brief: SceneBrief | None = None
    cast: list[CastEntry] | None = None
    outline_node_ids: list[UUID] | None = None

    @model_validator(mode="after")
    def reject_null_plan_fields(self) -> Self:
        for field in self.model_fields_set - {"place_id", "revision"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DraftText(StrictFields):
    text: ProseText
    parent_ids: list[UUID] = Field(default_factory=list)


class VersionText(StrictFields):
    text: ProseText
    remarks: UserText | None = None


class StyleSample(StrictFields):
    label: UserText
    text: UserText


class Writing(StrictFields):
    revision: Annotated[StrictInt, Field(ge=1)] = 1
    style_notes: UserText = ""
    style_samples: list[StyleSample] = Field(default_factory=list, max_length=3)
    revealed_before: Annotated[UserText, Field(max_length=1000)] = ""
    scene_length: SceneLength = 2500
    context_size: Size = "standard"
    scene_budget_usd: Annotated[
        str, Field(pattern=r"^(0|[1-9][0-9]{0,8})(\.[0-9]{1,9})?$")
    ] = "2"


class EarlierText(StrictFields):
    version_id: UUID
    characters: Annotated[StrictInt, Field(ge=0)]


class SceneOutlineMap(StrictFields):
    hash: Digest
    depth: Annotated[StrictInt, Field(ge=0)] | None
    count: Annotated[StrictInt, Field(ge=0)]


class SceneContextManifest(StrictFields):
    # Only structured identifiers and measurements from context assembly belong here.
    schema_version: Literal[1] = 1
    outline_map: SceneOutlineMap | None = None
    node_revisions: dict[UUID, int] = Field(default_factory=dict)
    entity_revisions: dict[UUID, int] = Field(default_factory=dict)
    reveal_scene_ids: list[UUID] = Field(default_factory=list)
    rule_ids: list[UUID] = Field(default_factory=list)
    earlier_text: list[EarlierText] = Field(default_factory=list)
    next_text: EarlierText | None = None
    screenplay_before: EarlierText | None = None
    style_hash: Digest | None = None
    style_lengths: list[int] = Field(default_factory=list)
    scene_revision: int
    context_size: Size
    approach_item_id: UUID | None = None
    instruction_hash: Digest | None = None
    base_version_id: UUID | None = None
    prompt_versions: list[int] = Field(default_factory=list)
    cut_details: list[ContextCut] = Field(default_factory=list)


class SceneManifest(SceneContextManifest):
    provider: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]{1,64}$")]
    model: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_./:-]{1,255}$")]
    call_id: UUID

    @classmethod
    def from_storage(cls, data: dict[str, object]) -> Self:
        # Early stored manifests used a second, unstructured cuts field.
        return cls.model_validate(
            {key: value for key, value in data.items() if key != "cuts"}
        )
