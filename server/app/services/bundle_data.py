from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StrictInt

from app.services.entity_data import EntityContent, Note, RevisionNumber, StrictFields
from app.services.ideas import IdeaCreate, IdeaStatus
from app.services.outline_data import NodeFields
from app.services.project_data import ProjectCreate, ProjectRuleCreate
from app.services.project_settings import ProjectSettings

FORMAT: Literal["inkstage.bundle"] = "inkstage.bundle"
FORMAT_VERSION = 1
MAX_BUNDLE_BYTES = 20 * 1024 * 1024
type ExportScope = Literal["project", "node", "entities"]


class Record(StrictFields):
    id: UUID
    created_at: AwareDatetime | None = None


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


class Bundle(StrictFields):
    format: Literal["inkstage.bundle"]
    format_version: Annotated[StrictInt, Field(ge=1)]
    exported_at: AwareDatetime | None = None
    scope: ExportScope = "project"
    project: ProjectCreate
    settings: ProjectSettings | None = None
    rules: list[BundleRule] = Field(default_factory=list, max_length=200)
    entities: list[BundleEntity] = Field(default_factory=list, max_length=5_000)
    entity_revisions: (
        Annotated[list[BundleRevision], Field(max_length=20_000)] | None
    ) = None
    outline_nodes: list[BundleNode] = Field(default_factory=list, max_length=5_000)
    ideas: list[BundleIdea] = Field(default_factory=list, max_length=5_000)


class DroppedReference(StrictFields):
    record: UUID
    field: str
    target: UUID


class ImportResult(StrictFields):
    project_id: UUID
    counts: dict[str, int]
    dropped_references: list[DroppedReference]
