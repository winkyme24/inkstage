from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.services.output_data import LayoutMark, LayoutSettings, MissingText, OutputForm
from app.services.scene_assembly import AssemblyReport, AssemblyScene
from app.services.scene_data import VersionFormat

type FileFormat = Literal["txt", "markdown", "docx", "epub"]
type OutputInput = Literal["scenes", "layout", "speakers", "prose_choice"]
type OutputWord = Literal[
    "unplaced", "missing_text", "contents", "untitled", "speakers"
]
type OutputCapability = Literal["text"]
type HeadingKind = Literal["chapter", "volume", "episode"]
type HeadingNumberIssue = Literal["repeated", "skipped", "unreadable"]
DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
EPUB_MEDIA_TYPE = "application/epub+zip"


class OutputInfo(BaseModel):
    id: OutputForm
    feature: str | None = None
    inputs: tuple[OutputInput, ...]
    text_format: VersionFormat
    capabilities: tuple[OutputCapability, ...]
    formats: tuple[FileFormat, ...] = ()


@dataclass(frozen=True)
class OutputScenes:
    scenes: tuple[AssemblyScene, ...]
    report: AssemblyReport
    live_ids: tuple[UUID, ...]
    placed_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class OutputContext:
    """Owner-scoped read snapshot, detached before rendering."""

    project_id: UUID
    project_name: str
    writing_language: str
    form: OutputForm
    settings: LayoutSettings | None
    marks: tuple[LayoutMark, ...]
    assembly: OutputScenes | None
    words: Mapping[OutputWord, str]
    layout_revision: int | None = None
    speakers: Mapping[str, str] = field(default_factory=dict)
    prose_changed: tuple[UUID, ...] = ()
    unselected_adaptations: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class ExportOptions:
    first: int | None = None
    last: int | None = None
    split: bool = False
    first_scene: UUID | None = None
    last_scene: UUID | None = None


class NumberNotice(BaseModel):
    scene_id: UUID
    kind: HeadingKind
    reason: HeadingNumberIssue
    expected: int
    actual: int | None


class PunctuationNotice(BaseModel):
    scene_id: UUID
    half_width: int
    straight_quotes: int
    ellipses: int
    dashes: int


class RemovedCharacters(BaseModel):
    field: str
    scene_id: UUID | None = None
    count: int


class ChapterLength(BaseModel):
    scene_id: UUID
    characters: int


class DoubtfulScreenplayLines(BaseModel):
    scene_id: UUID
    lines: list[int]


class ContentsChapter(BaseModel):
    scene_id: UUID
    heading: str
    volume_id: UUID | None
    volume_heading: str | None
    scenes: list[UUID]


class OutputReport(AssemblyReport):
    left_out: list[UUID] = Field(default_factory=list)
    stranded_marks: list[UUID] = Field(default_factory=list)
    empty_volumes: list[UUID] = Field(default_factory=list)
    empty_chapters: list[UUID] = Field(default_factory=list)
    heading_numbers: list[NumberNotice] = Field(default_factory=list)
    punctuation: list[PunctuationNotice] = Field(default_factory=list)
    removed_characters: list[RemovedCharacters] = Field(default_factory=list)
    chapters: list[ChapterLength] = Field(default_factory=list)
    characters: int = 0
    not_adapted: list[UUID] = Field(default_factory=list)
    prose_changed: list[UUID] = Field(default_factory=list)
    unselected_adaptations: list[UUID] = Field(default_factory=list)
    doubtful_lines: list[DoubtfulScreenplayLines] = Field(default_factory=list)
    contents: list[ContentsChapter] = Field(default_factory=list)
    layout_revision: int | None = None
    missing_text: MissingText = "placeholder"

    def counts(self) -> dict[str, int]:
        return {
            field: len(value) if isinstance(value, list) else value
            for field, value in self
            if field not in {"contents", "layout_revision", "missing_text"}
        }


@dataclass(frozen=True)
class RenderedOutput:
    content: bytes
    media_type: str
    filename: str
    report: OutputReport


class FileOutput(Protocol):
    info: OutputInfo

    def report(
        self, ctx: OutputContext, options: ExportOptions | None = None
    ) -> OutputReport: ...

    def render(
        self, ctx: OutputContext, format: FileFormat, options: ExportOptions
    ) -> RenderedOutput: ...
