from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.core.schema import StrictFields
from app.services.manuscript_import.reader_data import (
    EntryPreview,
    HeadingCandidate,
    ImportChoices,
    ImportReport,
    ManuscriptEncoding,
    ManuscriptKind,
    SourcePlace,
)
from app.services.output_data import LayoutChange, LayoutMark


class PlannedScene(StrictFields):
    entry_id: int
    title: str
    part: int
    parts: int
    position: int
    place: SourcePlace
    characters: int
    book_heading: str | None = None
    book_volume: str | None = None


class PlannedFrontMatter(StrictFields):
    entry_id: int
    characters: int


class ManuscriptImportSummary(StrictFields):
    import_id: UUID
    removed: bool
    created_at: datetime
    chapter_count: int
    remaining_chapter_count: int
    scene_count: int
    remaining_scene_count: int


class ManuscriptPreview(StrictFields):
    import_id: UUID
    scenes: list[PlannedScene]
    front_matter: list[PlannedFrontMatter]
    kind: ManuscriptKind
    encoding: ManuscriptEncoding | None
    sample: list[str]
    file_hash: str
    token: str
    entries: list[EntryPreview]
    heading_candidates: list[HeadingCandidate]
    choices: ImportChoices
    report: ImportReport


class ImportedManuscript(StrictFields):
    import_id: UUID
    scene_ids: list[UUID]
    remaining_scene_ids: list[UUID]
    report: ImportReport
    layout_changes: list[LayoutChange]


class RemovedManuscript(StrictFields):
    removed_scene_ids: list[UUID]
    kept_scene_ids: list[UUID]
    layout_changes: list[LayoutChange]


@dataclass
class Prepared:
    preview: ManuscriptPreview
    front_matter: list[str]
    marks: list[LayoutMark]
    versions: list[dict[str, object]]
    numbered_entries: set[int]
    claims_hash: str
    matching_token: bool
    submitted_token: str | None
    accepted_difference: int | None
