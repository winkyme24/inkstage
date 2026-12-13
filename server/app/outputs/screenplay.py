from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from app.core.errors import AppError
from app.outputs.contracts import (
    DOCX_MEDIA_TYPE,
    ChapterLength,
    DoubtfulScreenplayLines,
    ExportOptions,
    FileFormat,
    OutputContext,
    OutputInfo,
    OutputReport,
    RenderedOutput,
)
from app.outputs.headings import HeadingCounter
from app.outputs.publication import (
    Paragraph,
    Publication,
    Section,
    measure_text,
    publication_for,
)
from app.outputs.word import write_word
from app.services.entity_data import invalid_field
from app.services.output_data import ReadingScene, ScreenplayLayoutSettings
from app.services.output_grouping import chapters
from app.services.scene_assembly import AssemblyScene
from app.services.screenplay_reader import (
    ScreenplayLine,
    ScreenplayReading,
    read_screenplay,
)
from app.services.text_markdown import file_text, text_lines


@dataclass
class Episode:
    heading: str | None
    scenes: list[tuple[AssemblyScene, ScreenplayReading | None]] = field(
        default_factory=list
    )
    characters: int = 0


def screenplay_paragraph(line: ScreenplayLine, *, doubtful: bool) -> Paragraph:
    raw = line.raw.rstrip("\r\n")
    if not raw.strip():
        return Paragraph(raw)
    if line.kind == "speech":
        assert line.speaker is not None and line.words is not None
        style: Literal["VoiceOver", "Speech"] = (
            "VoiceOver" if line.voice_over else "Speech"
        )
        if doubtful:
            return Paragraph(raw, screenplay_style=style)
        indent = raw[: len(raw) - len(raw.lstrip())]
        direction = f"（{line.aside}）" if line.aside is not None else ""
        words = line.words.lstrip(" \t")
        return Paragraph(
            f"{indent}{line.speaker}{direction}：{words}",
            screenplay_style=style,
        )
    if doubtful:
        return Paragraph(raw)
    if line.kind == "cast":
        return Paragraph(raw, screenplay_style="CastLine")
    if line.kind == "transition":
        return Paragraph(raw, screenplay_style="Direction")
    return Paragraph(
        raw if raw.lstrip().startswith("△") else f"△ {raw.lstrip()}",
        screenplay_style="Action",
    )


@dataclass
class ScriptPages:
    cast_label: str
    number: int = 0
    paragraphs: list[Paragraph] = field(default_factory=list)
    cast: dict[str, None] = field(default_factory=dict)
    cast_position: int | None = None
    authored_cast: bool = False

    def finish_scene(self) -> None:
        if self.cast_position is not None and self.cast and not self.authored_cast:
            self.paragraphs.insert(
                self.cast_position,
                Paragraph(
                    f"{self.cast_label}：{'、'.join(self.cast)}",
                    screenplay_style="CastLine",
                ),
            )
        self.cast.clear()
        self.cast_position = None
        self.authored_cast = False

    def separate_scene(self) -> None:
        while self.paragraphs and not self.paragraphs[-1].text.strip():
            self.paragraphs.pop()
        if self.paragraphs:
            self.paragraphs.append(Paragraph(""))

    def add(self, text: str, reading: ScreenplayReading) -> None:
        doubtful = frozenset(reading.doubtful_lines)
        self.finish_scene()
        separate_at_start = bool(self.paragraphs and text.strip())
        for index, line in enumerate(reading.lines, 1):
            if separate_at_start:
                if not line.raw.strip():
                    continue
                self.separate_scene()
                separate_at_start = False
            if line.kind == "scene":
                follows_scene = self.cast_position is not None
                self.finish_scene()
                if follows_scene:
                    self.separate_scene()
                self.number += 1
                self.paragraphs.append(
                    Paragraph(
                        f"{self.number}　{line.heading}", screenplay_style="SceneLine"
                    )
                )
                self.cast_position = len(self.paragraphs)
                continue
            if self.cast_position is not None:
                if line.cast_name is not None:
                    self.cast[line.cast_name] = None
                if line.kind == "cast" and not any(
                    paragraph.text.strip()
                    for paragraph in self.paragraphs[self.cast_position :]
                ):
                    self.authored_cast = True
            self.paragraphs.append(
                screenplay_paragraph(line, doubtful=index in doubtful)
            )
        if text.endswith(("\r", "\n")):
            self.paragraphs.append(Paragraph(""))

    def take_paragraphs(self) -> list[Paragraph]:
        self.finish_scene()
        result, self.paragraphs = self.paragraphs, []
        return result


def screenplay_plan(
    ctx: OutputContext, settings: ScreenplayLayoutSettings
) -> tuple[list[Episode], list[Episode], OutputReport]:
    assembly = ctx.assembly
    assert assembly is not None
    report = OutputReport(
        **assembly.report.model_dump(),
        layout_revision=ctx.layout_revision,
        missing_text=settings.missing_text,
    )
    report.not_adapted = list(report.not_chosen)
    report.prose_changed = list(ctx.prose_changed)
    report.unselected_adaptations = list(ctx.unselected_adaptations)
    marks = {mark.scene_id: mark for mark in ctx.marks}
    live_ids = set(assembly.live_ids)
    report.left_out = [
        key for key in assembly.live_ids if key in marks and marks[key].left_out
    ]
    report.stranded_marks = [
        mark.scene_id
        for mark in ctx.marks
        if mark.start in {"chapter", "volume"} and mark.scene_id not in live_ids
    ]
    for field_name, value in (
        ("title", ctx.project_name if settings.title is None else settings.title),
        ("author", settings.author),
        ("synopsis", settings.synopsis),
        ("note", settings.note),
    ):
        measure_text(report, value, field_name)
    groups = chapters(
        [
            ReadingScene(scene.id, scene.title)
            for scene in assembly.scenes
            if scene.placed
        ],
        marks,
        "screenplay",
    )
    counter = HeadingCounter(
        "episode", settings.episode_word, settings.numerals, settings.starting_number
    )
    episodes: dict[UUID, Episode] = {}
    unplaced = []
    for scene in assembly.scenes:
        if scene.id in marks and marks[scene.id].left_out:
            continue
        reading = None
        length = 0
        if scene.text is not None:
            length = measure_text(report, scene.text, "text", scene.id)
            reading = read_screenplay(scene.text, ctx.speakers)
            if reading.doubtful_lines:
                report.doubtful_lines.append(
                    DoubtfulScreenplayLines(
                        scene_id=scene.id, lines=list(reading.doubtful_lines)
                    )
                )
        elif settings.missing_text == "placeholder":
            measure_text(report, scene.title, "scene_title", scene.id)
        report.characters += length
        if not scene.placed:
            measure_text(report, scene.title, "scene_title", scene.id)
            unplaced.append(Episode(scene.title, [(scene, reading)], length))
            continue
        group = groups[scene.id]
        if group.first not in episodes:
            heading = None
            if (mark := marks.get(scene.id)) and (
                mark.start in {"chapter", "volume"}
                or any(
                    value is not None
                    for value in (mark.heading, mark.title, mark.numbered)
                )
            ):
                heading, _ = counter.heading(
                    scene.id,
                    mark.heading if mark.heading is not None else mark.volume_heading,
                    mark.title or mark.volume_title or scene.title,
                    mark.numbered
                    if mark.numbered is not None
                    else mark.volume_numbered,
                    report.heading_numbers,
                )
                measure_text(report, heading, "episode_heading", scene.id)
            episodes[group.first] = Episode(heading)
        episode = episodes[group.first]
        episode.scenes.append((scene, reading))
        episode.characters += length
    report.chapters = [
        ChapterLength(scene_id=identifier, characters=episode.characters)
        for identifier, episode in episodes.items()
    ]
    report.empty_chapters = [
        identifier for identifier, episode in episodes.items() if not episode.characters
    ]
    return list(episodes.values()), unplaced, report


def add_episode(
    pages: ScriptPages,
    episode: Episode,
    settings: ScreenplayLayoutSettings,
    placeholder: str,
) -> None:
    for scene, reading in episode.scenes:
        if reading is None:
            if settings.missing_text == "placeholder":
                pages.paragraphs.append(
                    Paragraph(placeholder.format(title=scene.title))
                )
        else:
            assert scene.text is not None
            pages.add(scene.text, reading)


def plain_paragraphs(book: Publication) -> Iterable[str]:
    yield book.title
    if book.author:
        yield book.author
    if book.front:
        yield ""
        yield from (paragraph.text for paragraph in book.front)
    for section in book.sections:
        yield ""
        if section.heading is not None:
            yield section.heading
        yield from (paragraph.text for paragraph in section.body)


def episode_range(
    report: OutputReport, options: ExportOptions
) -> tuple[int, int, bool]:
    ids = [chapter.scene_id for chapter in report.chapters]
    start_id, end_id = options.first_scene, options.last_scene
    if start_id is not None or end_id is not None:
        if (
            start_id is None
            or end_id is None
            or start_id not in ids
            or end_id not in ids
        ):
            raise AppError("export.range_changed", 409)
        first, last = ids.index(start_id) + 1, ids.index(end_id) + 1
        if first > last:
            raise AppError("export.range_changed", 409)
        return first, last, True
    first, last = options.first or 1, options.last or len(ids)
    ranged = options.first is not None or options.last is not None
    if ranged and not 1 <= first <= last <= len(ids):
        raise invalid_field("query.from", "export_range")
    return first, last, ranged


def episode_report(
    report: OutputReport, episodes: list[Episode], first: int, last: int
) -> OutputReport:
    selected = episodes[first - 1 : last]
    ids = {scene.id for episode in selected for scene, _ in episode.scenes}
    return report.model_copy(
        update={
            "characters": sum(episode.characters for episode in selected),
            "chapters": report.chapters[first - 1 : last],
            "unplaced": [],
            "left_out": [],
            "stranded_marks": [],
            **{
                field: [
                    identifier
                    for identifier in getattr(report, field)
                    if identifier in ids
                ]
                for field in (
                    "not_chosen",
                    "not_adapted",
                    "unfinished",
                    "prose_changed",
                    "unselected_adaptations",
                    "draft_differs",
                    "empty_chapters",
                )
            },
            "doubtful_lines": [
                row for row in report.doubtful_lines if row.scene_id in ids
            ],
            "heading_numbers": [
                row for row in report.heading_numbers if row.scene_id in ids
            ],
            "removed_characters": [
                row
                for row in report.removed_characters
                if row.scene_id is None or row.scene_id in ids
            ],
        }
    )


class ScreenplayOutput:
    info = OutputInfo(
        id="screenplay",
        inputs=("scenes", "layout", "speakers", "prose_choice"),
        text_format="screenplay",
        capabilities=(),
        formats=("txt", "docx"),
    )

    def report(
        self, ctx: OutputContext, options: ExportOptions | None = None
    ) -> OutputReport:
        if options and options.split:
            raise invalid_field("query.split", "export_format")
        settings = ctx.settings
        assert isinstance(settings, ScreenplayLayoutSettings)
        episodes, _, report = screenplay_plan(ctx, settings)
        first, last, ranged = episode_range(report, options or ExportOptions())
        return episode_report(report, episodes, first, last) if ranged else report

    def render(
        self, ctx: OutputContext, format: FileFormat, options: ExportOptions
    ) -> RenderedOutput:
        settings = ctx.settings
        assert isinstance(settings, ScreenplayLayoutSettings)
        if format not in self.info.formats or options.split:
            raise invalid_field(
                "query.split" if options.split else "query.format", "export_format"
            )
        episodes, unplaced, report = screenplay_plan(ctx, settings)
        first, last, ranged = episode_range(report, options)
        sections: list[Section] = []
        pages = ScriptPages(ctx.words["speakers"])
        for index, episode in enumerate(episodes, 1):
            if settings.scene_numbering == "per_episode":
                pages.number = 0
            add_episode(pages, episode, settings, ctx.words["missing_text"])
            body = pages.take_paragraphs()
            if first <= index <= last:
                sections.append(
                    Section(
                        "script" if episode.heading is None else "chapter",
                        episode.heading,
                        1,
                        body,
                    )
                )
        if unplaced and not ranged:
            if settings.scene_numbering == "per_episode":
                pages.number = 0
            sections.append(Section("unplaced", ctx.words["unplaced"], 1, []))
            for episode in unplaced:
                add_episode(pages, episode, settings, ctx.words["missing_text"])
                sections.append(
                    Section("scene", episode.heading or "", 2, pages.take_paragraphs())
                )
        book = publication_for(ctx, settings, sections)
        if ranged:
            report = episode_report(report, episodes, first, last)
        if format == "docx":
            return RenderedOutput(
                write_word(book), DOCX_MEDIA_TYPE, "screenplay.docx", report
            )
        text = file_text("\n".join(plain_paragraphs(book)))
        content = "\r\n".join(text_lines(text)).encode(settings.text_encoding)
        return RenderedOutput(
            content,
            f"text/plain; charset={settings.text_encoding}",
            "screenplay.txt",
            report,
        )
