from dataclasses import dataclass
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from app.core.user_text import UserText
from app.services.entity_data import StrictFields

MAX_LAYOUT_HEADING = 500
MAX_IMPORTED_FRONT_MATTER_ENTRIES = 20
MAX_IMPORTED_FRONT_MATTER_CHARACTERS = 30_000

LayoutHeading = Annotated[UserText, Field(max_length=MAX_LAYOUT_HEADING)]
ImportedFrontMatter = Annotated[
    UserText, Field(max_length=MAX_IMPORTED_FRONT_MATTER_CHARACTERS)
]

type OutputForm = Literal["novel", "screenplay"]
type LayoutAct = Literal[
    "create", "move", "delete", "restore", "leave_out", "bring_back"
]
OUTPUT_FORMS: tuple[OutputForm, ...] = ("novel", "screenplay")
type LayoutChangeCode = Literal[
    "chapter_transferred",
    "volume_transferred",
    "volume_empty",
    "volume_changed",
    "marks_restored",
    "start_retained",
    "volume_closed",
    "volume_moved",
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
    affected_scene_ids: list[UUID] = Field(default_factory=list)


class LayoutMark(StrictFields):
    scene_id: UUID
    start: Literal["chapter", "volume", "join", "continue"] | None = None
    heading: LayoutHeading | None = None
    title: LayoutHeading | None = None
    numbered: bool | None = None
    volume_heading: LayoutHeading | None = None
    volume_title: LayoutHeading | None = None
    volume_numbered: bool | None = None
    left_out: bool = False


class Neighbours(StrictFields):
    left: UUID | None
    right: UUID | None


class MarkChange(StrictFields):
    scene_id: UUID
    before: LayoutMark | None
    after: LayoutMark | None

    @model_validator(mode="after")
    def check_marks(self) -> Self:
        if self.before == self.after or any(
            mark.scene_id != self.scene_id for mark in (self.before, self.after) if mark
        ):
            raise ValueError("Act record marks must change the named scene's mark")
        return self


class ActRecord(StrictFields):
    scene_id: UUID
    act: LayoutAct
    before: Neighbours | None
    after: Neighbours | None
    marks: list[MarkChange]

    @model_validator(mode="after")
    def unique_marks(self) -> Self:
        if len({mark.scene_id for mark in self.marks}) != len(self.marks):
            raise ValueError("An act record must name each changed mark once")
        return self

    def scene_ids(self) -> set[UUID]:
        return {
            self.scene_id,
            *(
                identifier
                for position in (self.before, self.after)
                if position is not None
                for identifier in (position.left, position.right)
                if identifier is not None
            ),
            *(mark.scene_id for mark in self.marks),
        }


class CommonLayoutSettings(StrictFields):
    schema_version: Literal[1] = 1
    title: LayoutHeading | None = None
    author: UserText = ""
    synopsis: Annotated[UserText, Field(max_length=2000)] = ""
    note: Annotated[UserText, Field(max_length=1000)] = ""
    numerals: Literal["chinese", "arabic"] = "chinese"
    starting_number: Annotated[StrictInt, Field(ge=1)] = 1
    missing_text: Literal["placeholder", "omit"] = "placeholder"
    text_encoding: Literal["utf-8", "gb18030"] = "utf-8"


class NovelLayoutSettings(CommonLayoutSettings):
    form: Literal["novel"] = "novel"
    imported_front_matter: list[ImportedFrontMatter] = Field(
        default_factory=list, max_length=MAX_IMPORTED_FRONT_MATTER_ENTRIES
    )
    chapter_word: Literal["章", "回", "节", "none"] = "章"
    volume_word: Literal["卷", "部", "none"] = "卷"
    scene_break: Literal["empty_line", "mark", "none"] = "empty_line"
    paragraph_indent: bool = True
    empty_line_between_paragraphs: bool = False


class ScreenplayLayoutSettings(CommonLayoutSettings):
    form: Literal["screenplay"] = "screenplay"
    screenplay_kind: Literal["film", "series", "short_series"] = "series"
    allow_voice_over: bool = False
    adaptation_notes: Annotated[UserText, Field(max_length=1000)] = ""
    episode_word: Literal["集", "none"] = "集"
    scene_numbering: Literal["continuous", "per_episode"] = "continuous"


type LayoutSettings = Annotated[
    NovelLayoutSettings | ScreenplayLayoutSettings, Field(discriminator="form")
]


@dataclass(frozen=True)
class ReadingScene:
    id: UUID
    title: str
