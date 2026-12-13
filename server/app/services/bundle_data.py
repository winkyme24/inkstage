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
from app.services.output_data import ActRecord, LayoutMark, LayoutSettings, OutputForm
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
    VersionFormat,
    VersionText,
    Writing,
)

FORMAT: Literal["inkstage.bundle"] = "inkstage.bundle"
FORMAT_VERSION = 3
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
    format: VersionFormat = "prose"
    source_version_id: UUID | None = None

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if (self.origin == "generated") != (self.saved_as == "generated"):
            raise ValueError("Version origin and saving moment disagree")
        if (self.origin == "imported") != (self.saved_as == "imported"):
            raise ValueError("Imported origin and saving moment disagree")
        if self.format == "prose" and self.source_version_id is not None:
            raise ValueError("Only screenplay versions can have a prose source")
        return self


class BundleDraft(DraftText):
    origin: DraftOrigin | None = None
    parent_count: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)] | None = None
    source_version_id: UUID | None = None


class BundleAdaptation(StrictFields):
    form: Literal["screenplay"] = "screenplay"
    chosen_version_id: UUID | None = None
    checked_version_id: UUID | None = None
    checked_explicitly: bool = False


class BundleLayout(Record):
    form: OutputForm
    settings: LayoutSettings
    marks: list[LayoutMark] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["scenes"]
    )
    act_records: list[ActRecord] = Field(
        default_factory=list, max_length=BUNDLE_LIST_LIMITS["scenes"]
    )

    @model_validator(mode="after")
    def check_form_and_records(self) -> Self:
        if self.settings.form != self.form:
            raise ValueError("Layout settings must match the layout form")
        if len({item.scene_id for item in self.act_records}) != len(self.act_records):
            raise ValueError("A scene can have only one act record in a layout")
        return self


class DroppedReference(StrictFields):
    record: UUID
    field: str
    target: UUID


class BundleScene(Record, ScenePlan):
    narrative_pos: ScenePosition | None = None
    deleted_at: AwareDatetime | None = None
    chosen_version_id: UUID | None = None
    versions: list[BundleSceneVersion] = Field(default_factory=list)
    draft: BundleDraft | None = None
    screenplay_draft: BundleDraft | None = None
    adaptation: BundleAdaptation | None = None
    erased_source_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_SCENE_VERSIONS
    )

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if self.draft is not None and self.draft.source_version_id is not None:
            raise ValueError("Only screenplay drafts can have a prose source")
        known = {row.id: row.format for row in self.versions}
        prose_sources = {version.source_version_id for version in self.versions}
        if self.screenplay_draft is not None:
            prose_sources.add(self.screenplay_draft.source_version_id)
        choices: list[tuple[UUID | None, VersionFormat]] = [
            (self.chosen_version_id, "prose")
        ]
        if self.adaptation is not None:
            choices.append((self.adaptation.chosen_version_id, "screenplay"))
            prose_sources.add(self.adaptation.checked_version_id)
        choices.extend((identifier, "prose") for identifier in prose_sources)
        for identifier, format in choices:
            if identifier is not None and known.get(identifier, format) != format:
                raise ValueError("A version reference has the wrong format")
        if not set(self.erased_source_ids) <= prose_sources:
            raise ValueError("An erased source must be referenced")
        return self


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
    layouts: list[BundleLayout] = Field(default_factory=list, max_length=2)
    dropped_references: list[DroppedReference] = Field(default_factory=list)

    @property
    def scene_version_count(self) -> int:
        return sum(
            len(scene.versions) + len(scene.erased_source_ids) for scene in self.scenes
        )

    @model_validator(mode="after")
    def validate_scene_bundle(self) -> Self:
        if self.format_version == 1 and (
            self.scenes or self.writing is not None or self.omitted_generated_versions
        ):
            raise ValueError("Scene data requires bundle format version 2")
        if self.format_version < 3 and (
            self.layouts
            or self.dropped_references
            or any(
                scene.adaptation is not None
                or scene.screenplay_draft is not None
                or scene.erased_source_ids
                or any(
                    row.format != "prose"
                    or row.source_version_id is not None
                    or row.origin == "imported"
                    for row in scene.versions
                )
                for scene in self.scenes
            )
        ):
            raise ValueError("Text output data requires bundle format version 3")
        if len({row.form for row in self.layouts}) != len(self.layouts):
            raise ValueError("A bundle can only have one layout per form")
        if self.scene_version_count > MAX_SCENE_VERSIONS:
            raise ValueError(
                f"The bundle exceeds the {MAX_SCENE_VERSIONS}-version limit"
            )
        return self


class ImportResult(StrictFields):
    project_id: UUID
    counts: dict[str, int]
    dropped_references: list[DroppedReference]
