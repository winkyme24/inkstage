from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    Field,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.services.entity_data import EntityContent, Note, RevisionNumber, StrictFields
from app.services.ideas import IdeaCreate, IdeaStatus
from app.services.outline_data import NodeFields
from app.services.project_data import ProjectCreate, ProjectRuleCreate
from app.services.project_settings import ProjectSettings
from app.services.scene_data import (
    DraftOrigin,
    DraftText,
    Flavour,
    Origin,
    SavedAs,
    SceneNote,
    ScenePlan,
    ScenePosition,
    SceneTitle,
    Stop,
    VersionText,
    Writing,
)

FORMAT: Literal["inkstage.bundle"] = "inkstage.bundle"
FORMAT_VERSION = 2
MAX_BUNDLE_BYTES = 32 * 1024 * 1024
MAX_SCENE_VERSIONS = 5_000
BUNDLE_LIST_LIMITS = {
    "rules": 200,
    "entities": 5_000,
    "entity_revisions": 20_000,
    "outline_nodes": 5_000,
    "ideas": 5_000,
    "scenes": 5_000,
}
EARLIEST_CREATED_AT = datetime(1970, 1, 1, tzinfo=UTC)
type ExportScope = Literal["project", "node", "entities", "scenes"]


class Record(StrictFields):
    id: UUID
    created_at: AwareDatetime | None = None

    @field_validator("created_at")
    @classmethod
    def validate_created_at(
        cls, value: datetime | None, info: ValidationInfo
    ) -> datetime | None:
        if value is None or info.context is STORED_TEXT:
            return value
        try:
            instant = value.astimezone(UTC)
        except OverflowError:
            raise ValueError("created_at is outside the supported UTC range") from None
        if not EARLIEST_CREATED_AT <= instant <= utc_now():
            raise ValueError("created_at must be between the Unix epoch and now")
        return value


class BundleRule(Record, ProjectRuleCreate):
    pass


class BundleEntity(Record, EntityContent):
    pass


class BundleRevision(Record):
    entity_id: UUID
    revision: RevisionNumber
    snapshot: EntityContent
    note: Note | None = None


class BundleNode(Record, NodeFields):
    parent_id: UUID | None = None
    position: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)] | None = None


class BundleIdea(Record, IdeaCreate):
    status: IdeaStatus = "loose"


class BundleSceneVersion(Record, VersionText):
    origin: Origin
    saved_as: SavedAs
    parent_ids: list[UUID] = Field(default_factory=list)
    flavour: Flavour | None = None
    title: SceneTitle | None = None
    stop: Stop | None = None
    note: SceneNote | None = None
    ever_chosen: bool = False

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if (self.origin == "generated") != (self.saved_as == "generated"):
            raise ValueError("Version origin and saving moment disagree")
        return self


class BundleDraft(DraftText):
    origin: DraftOrigin | None = None
    parent_count: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)] | None = None


class BundleScene(Record, ScenePlan):
    narrative_pos: ScenePosition | None = None
    deleted_at: AwareDatetime | None = None
    chosen_version_id: UUID | None = None
    versions: list[BundleSceneVersion] = Field(default_factory=list)
    draft: BundleDraft | None = None


class Bundle(StrictFields):
    format: Literal["inkstage.bundle"]
    format_version: Annotated[StrictInt, Field(ge=1)]
    exported_at: AwareDatetime | None = None
    scope: ExportScope = "project"
    project: ProjectCreate
    settings: ProjectSettings | None = None
    rules: list[BundleRule] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["rules"]
    )
    entities: list[BundleEntity] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["entities"]
    )
    entity_revisions: (
        Annotated[
            list[BundleRevision],
            Field(max_length=BUNDLE_LIST_LIMITS["entity_revisions"]),
        ]
        | None
    ) = None
    outline_nodes: list[BundleNode] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["outline_nodes"]
    )
    ideas: list[BundleIdea] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["ideas"]
    )
    writing: Writing | None = None
    scenes: list[BundleScene] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["scenes"]
    )
    omitted_generated_versions: Annotated[StrictInt, Field(ge=0)] = 0

    @property
    def scene_version_count(self) -> int:
        return sum(len(scene.versions) for scene in self.scenes)

    @model_validator(mode="after")
    def validate_scene_bundle(self) -> Self:
        if self.format_version == 1 and (
            self.scenes or self.writing is not None or self.omitted_generated_versions
        ):
            raise ValueError("Scene data requires bundle format version 2")
        if self.scene_version_count > MAX_SCENE_VERSIONS:
            raise ValueError(
                f"The bundle exceeds the {MAX_SCENE_VERSIONS}-version limit"
            )
        return self


class DroppedReference(StrictFields):
    record: UUID
    field: str
    target: UUID


class ImportResult(StrictFields):
    project_id: UUID
    counts: dict[str, int]
    dropped_references: list[DroppedReference]
