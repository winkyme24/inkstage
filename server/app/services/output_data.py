from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictInt

from app.core.user_text import UserText
from app.services.entity_data import StrictFields

type OutputForm = Literal["novel", "screenplay"]
type LayoutStart = Literal["chapter", "volume", "join", "continue"]
type ChapterWord = Literal["章", "回", "节", "集", "none"]
type VolumeWord = Literal["卷", "部", "none"]
type HeadingNumerals = Literal["chinese", "arabic"]
type SceneBreak = Literal["empty_line", "mark", "none"]
type MissingText = Literal["placeholder", "omit"]
type TextEncoding = Literal["utf-8", "gb18030"]
type ScreenplayKind = Literal["film", "series", "short_series"]
type SceneNumbering = Literal["continuous", "per_episode"]
OUTPUT_FORMS: tuple[OutputForm, ...] = ("novel", "screenplay")
type LayoutChangeCode = Literal[
    "chapter_transferred",
    "volume_transferred",
    "volume_empty",
    "volume_changed",
    "chapter_restored",
    "volume_restored",
    "scene_joined",
    "chapter_changed",
    "break_added",
]


class LayoutChange(StrictFields):
    form: OutputForm
    code: LayoutChangeCode
    scene_id: UUID
    other_scene_id: UUID | None = None
    previous_scene_id: UUID | None = None
    chapter: str | None = None
    volume: str | None = None


class LayoutMark(StrictFields):
    scene_id: UUID
    start: LayoutStart | None = None
    heading: UserText | None = None
    title: UserText | None = None
    numbered: bool | None = None
    volume_heading: UserText | None = None
    volume_title: UserText | None = None
    volume_numbered: bool | None = None
    left_out: bool = False


class Transfer(StrictFields):
    before: LayoutMark | None
    after: LayoutMark


class Handoff(StrictFields):
    original: LayoutMark
    left: UUID | None
    right: UUID | None
    transfers: list[Transfer]
    chapter: bool
    volume: bool

    def scene_ids(self) -> set[UUID]:
        return {
            self.original.scene_id,
            *(identifier for identifier in (self.left, self.right) if identifier),
            *(item.after.scene_id for item in self.transfers),
            *(item.before.scene_id for item in self.transfers if item.before),
        }


class LayoutOptions(StrictFields):
    schema_version: Literal[1] = 1
    title: UserText | None = None
    author: UserText = ""
    synopsis: Annotated[UserText, Field(max_length=2000)] = ""
    note: Annotated[UserText, Field(max_length=1000)] = ""
    imported_front_matter: list[UserText] = Field(default_factory=list)
    chapter_word: ChapterWord = "章"
    numerals: HeadingNumerals = "chinese"
    starting_number: Annotated[StrictInt, Field(ge=1)] = 1
    volume_word: VolumeWord = "卷"
    scene_break: SceneBreak = "empty_line"
    paragraph_indent: bool = True
    empty_line_between_paragraphs: bool = False
    missing_text: MissingText = "placeholder"
    text_encoding: TextEncoding = "utf-8"
    screenplay_kind: ScreenplayKind = "series"
    allow_voice_over: bool = False
    scene_numbering: SceneNumbering = "continuous"


class LayoutSettings(LayoutOptions):
    # Remember the exact handoff so undo survives a restart or a bundle round trip.
    handoffs: list[Handoff] = Field(default_factory=list)


@dataclass(frozen=True)
class ReadingScene:
    id: UUID
    title: str
