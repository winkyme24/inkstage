from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from app.core.user_text import UserText
from app.services.entity_data import StrictFields
from app.services.output_data import LayoutChange, LayoutMark

MAX_UPLOAD = 20 * 1024 * 1024
MAX_ENTRIES = 2000
MAX_VERSION = 30_000
MAX_LINES = 250_000
MAX_FINDINGS = 50_000

type ManuscriptKind = Literal["text", "markdown", "word"]
type ManuscriptEncoding = Literal[
    "utf-8", "utf-16", "utf-16-le", "utf-16-be", "gb18030", "big5"
]
type ManuscriptEntryKind = Literal["chapter", "front", "volume_head"]
type ManuscriptFinding = Literal[
    "chapter_number_gap",
    "chapter_number_repeated",
    "chapter_number_out_of_order",
    "contents",
    "encoding_mark",
    "encoding_unreadable",
    "encoding_replacement",
    "markdown_marker",
    "doubtful_heading",
    "heading_break",
    "heading_separator",
    "undefined_symbol",
    "undefined_number",
    "added_number",
    "emphasis",
    "footnote",
    "endnote",
    "comment",
    "table",
    "object",
    "text_box",
    "ruby",
    "tracked_change",
    "deleted_text",
    "hidden_text",
    "manual_break",
    "link",
    "field_instruction",
    "empty_field",
    "header_footer",
    "control_break",
    "control_removed",
    "unknown_element",
    "alternate_content",
    "paragraph_cut",
    "corrected_heading",
    "excluded",
    "sections",
]
type EntryPlacement = Literal["scene", "front_matter", "prepend", "omit"]
type DoubtfulHeadings = Literal["auto", "heading", "text"]
type HeadingCandidateStatus = Literal["heading", "doubtful", "text"]
type HeadingSourcePart = Literal["text", "word/document.xml"]


class EntryChoice(StrictFields):
    id: Annotated[StrictInt, Field(ge=1, le=MAX_ENTRIES)]
    heading: (
        Annotated[UserText, Field(max_length=500, pattern=r"^[^\r\n]*$")] | None
    ) = None
    volume_heading: (
        Annotated[UserText, Field(max_length=500, pattern=r"^[^\r\n]*$")] | None
    ) = None
    placement: EntryPlacement = "scene"
    merge: bool = False

    @model_validator(mode="after")
    def valid_combination(self) -> Self:
        if self.merge and self.placement != "scene":
            raise ValueError("A merged entry must be placed in a scene")
        return self


class HeadingChoice(StrictFields):
    part: HeadingSourcePart
    line: Annotated[StrictInt, Field(ge=1)] | None = None
    paragraph: Annotated[StrictInt, Field(ge=1)] | None = None
    heading: bool

    def location(self) -> tuple[str, int | None, int | None]:
        return self.part, self.line, self.paragraph

    @model_validator(mode="after")
    def valid_location(self) -> Self:
        if (self.line is not None, self.paragraph is not None) != (
            self.part == "text",
            self.part != "text",
        ):
            raise ValueError("A heading choice needs a text line or a Word paragraph")
        return self


class ImportChoices(StrictFields):
    marker: Annotated[UserText, Field(min_length=1, max_length=200)] | None = None
    one_chapter: bool = False
    sections_as_chapters: bool = False
    after_scene_id: UUID | None = None
    entries: list[EntryChoice] = Field(default_factory=list, max_length=MAX_ENTRIES)
    headings: list[HeadingChoice] = Field(default_factory=list, max_length=MAX_ENTRIES)
    doubtful_headings: DoubtfulHeadings = "auto"

    @model_validator(mode="after")
    def unique_choices(self) -> Self:
        if len({entry.id for entry in self.entries}) != len(self.entries):
            raise ValueError("An entry can only have one choice")
        if len({item.location() for item in self.headings}) != len(self.headings):
            raise ValueError("A line can only have one heading choice")
        return self


class SourcePlace(StrictFields):
    part: str
    line: int | None = None
    paragraph: int | None = None
    end: int | None = None
    column: int | None = None


class Finding(StrictFields):
    kind: ManuscriptFinding
    place: SourcePlace
    entry_id: int | None = None
    text: str | None = None
    detail: str | None = None
    occurrences: int = 1
    characters: int = 0


class HeadingCandidate(StrictFields):
    place: SourcePlace
    text: str
    status: HeadingCandidateStatus


class Figures(StrictFields):
    kept: int = 0
    reported: int = 0
    source: int = 0
    added: int = 0
    difference: int = 0


class EntryPreview(StrictFields):
    id: int
    kind: ManuscriptEntryKind
    heading: str | None
    volume_heading: str | None
    first_line: str
    place: SourcePlace
    figures: Figures


class ImportReport(StrictFields):
    figures: Figures
    entries_with_difference: list[int]
    difference_outside_entries: int
    findings: list[Finding]
    sections_inside_chapters: int
    entries: list[EntryPreview]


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
class Block:
    text: str
    place: SourcePlace
    source: int
    added: int = 0
    style_level: int | None = None
    contents: bool = False
    findings: list[Finding] = field(default_factory=list)
    structural: bool = True


@dataclass
class Decoded:
    kind: ManuscriptKind
    encoding: ManuscriptEncoding | None
    blocks: list[Block]
    source: int
    findings: list[Finding] = field(default_factory=list)
    heading_candidates: list[HeadingCandidate] = field(default_factory=list)


@dataclass(frozen=True)
class Chapter:
    title: str | None
    text: str
    heading: str | None
    volume_heading: str | None
    numbered: bool
    place: SourcePlace
    continuation: bool = False
    kind: ManuscriptEntryKind = "chapter"
    entry_id: int = 1
    source_blocks: tuple[Block, ...] = ()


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


def characters(text: str) -> int:
    return len(text) - text.count("\n") - text.count("\r")
