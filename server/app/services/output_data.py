from __future__ import annotations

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
type NovelForm = Literal["novel"]
type ScreenplayForm = Literal["screenplay"]
type LayoutStart = Literal["chapter", "volume", "join", "continue"]
type HeadingNumerals = Literal["chinese", "arabic"]
type MissingText = Literal["placeholder", "omit"]
type TextEncoding = Literal["utf-8", "gb18030"]
type ChapterWord = Literal["章", "回", "节", "none"]
type VolumeWord = Literal["卷", "部", "none"]
type SceneBreak = Literal["empty_line", "mark", "none"]
type ScreenplayKind = Literal["film", "series", "short_series"]
type EpisodeWord = Literal["集", "none"]
type SceneNumbering = Literal["continuous", "per_episode"]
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
    "import_start_available",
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
    scene_title: str | None = None
    other_scene_title: str | None = None
    previous_scene_title: str | None = None
    chapter: str | None = None
    volume: str | None = None
    affected_scene_ids: list[UUID] = Field(default_factory=list)
    original_mark: LayoutMark | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def check_original_mark(self) -> Self:
        if (
            self.original_mark is not None
            and self.original_mark.scene_id != self.scene_id
        ):
            raise ValueError("An original mark must match the scene in the notice")
        return self


class LayoutMark(StrictFields):
    scene_id: UUID
    start: LayoutStart | None = None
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


class ImportNeighbour(StrictFields):
    original: LayoutMark | None
    remaining: LayoutMark | None
    removed: bool


class ImportRestore(StrictFields):
    left: ImportNeighbour | None = None
    right: ImportNeighbour | None = None
    chapter_start: UUID | None = None


class ActRecord(StrictFields):
    scene_id: UUID
    act: LayoutAct
    before: Neighbours | None
    after: Neighbours | None
    marks: list[MarkChange]
    import_restore: ImportRestore | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    import_offer: LayoutMark | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def unique_marks(self) -> Self:
        if len({mark.scene_id for mark in self.marks}) != len(self.marks):
            raise ValueError("An act record must name each changed mark once")
        if (
            self.import_offer is not None
            and self.import_offer.scene_id != self.scene_id
        ):
            raise ValueError("An import offer must match the recorded scene")
        if self.import_restore is not None:
            if (
                self.act != "delete"
                or self.before is None
                or self.after is not None
                or not any(
                    mark.scene_id == self.scene_id and mark.before
                    for mark in self.marks
                )
            ):
                raise ValueError("Import restore requires a positioned deletion")
            for identifier, guard in (
                (self.before.left, self.import_restore.left),
                (self.before.right, self.import_restore.right),
            ):
                if (identifier is None) != (guard is None) or (
                    guard is not None
                    and any(
                        mark is not None and mark.scene_id != identifier
                        for mark in (guard.original, guard.remaining)
                    )
                ):
                    raise ValueError("Import guards must match the recorded neighbours")
        return self

    def original_import_mark(self) -> LayoutMark | None:
        if self.import_offer is not None or self.import_restore is None:
            return self.import_offer
        return next(
            (
                change.before
                for change in self.marks
                if change.scene_id == self.scene_id
            ),
            None,
        )

    def scene_ids(self) -> set[UUID]:
        return {
            self.scene_id,
            *(
                [self.import_restore.chapter_start]
                if self.import_restore is not None
                and self.import_restore.chapter_start is not None
                else []
            ),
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
    numerals: HeadingNumerals = "chinese"
    starting_number: Annotated[StrictInt, Field(ge=1, le=9999)] = 1
    missing_text: MissingText = "placeholder"
    text_encoding: TextEncoding = "utf-8"


class NovelLayoutSettings(CommonLayoutSettings):
    form: NovelForm = "novel"
    imported_front_matter: list[ImportedFrontMatter] = Field(
        default_factory=list, max_length=MAX_IMPORTED_FRONT_MATTER_ENTRIES
    )
    chapter_word: ChapterWord = "章"
    volume_word: VolumeWord = "卷"
    scene_break: SceneBreak = "empty_line"
    paragraph_indent: bool = True
    empty_line_between_paragraphs: bool = False
    word_chapter_page_break: bool = True


class ScreenplayLayoutSettings(CommonLayoutSettings):
    form: ScreenplayForm = "screenplay"
    screenplay_kind: ScreenplayKind = "series"
    allow_voice_over: bool = False
    adaptation_notes: Annotated[UserText, Field(max_length=1000)] = ""
    episode_word: EpisodeWord = "集"
    scene_numbering: SceneNumbering = "continuous"


type LayoutSettings = Annotated[
    NovelLayoutSettings | ScreenplayLayoutSettings, Field(discriminator="form")
]


@dataclass(frozen=True)
class ReadingScene:
    id: UUID
    title: str
