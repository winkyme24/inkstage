from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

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
    if doubtful or not raw.strip():
        return Paragraph(raw)
    if line.kind == "speech":
        assert line.speaker is not None and line.words is not None
        indent = raw[: len(raw) - len(raw.lstrip())]
        direction = f"（{line.aside}）" if line.aside is not None else ""
        words = line.words.lstrip(" \t")
        voice_over = (line.aside or "").strip().casefold() in {
            "画外音",
            "旁白",
            "v.o.",
            "vo",
        }
        return Paragraph(
            f"{indent}{line.speaker}{direction}：{words}",
            screenplay_style="VoiceOver" if voice_over else "Speech",
        )
    if line.kind == "transition":
        return Paragraph(raw, screenplay_style="Direction")
    return Paragraph(
        raw if raw.lstrip().startswith("△") else f"△ {raw}", screenplay_style="Action"
    )


@dataclass
class ScriptPages:
    cast_label: str
    number: int = 0
    paragraphs: list[Paragraph] = field(default_factory=list)
    cast: dict[str, None] = field(default_factory=dict)
    cast_position: int | None = None

    def finish_scene(self) -> None:
        if self.cast_position is not None and self.cast:
            self.paragraphs.insert(
                self.cast_position,
                Paragraph(
                    f"{self.cast_label}：{'、'.join(self.cast)}",
                    screenplay_style="CastLine",
                ),
            )
        self.cast.clear()
        self.cast_position = None

    def add(self, text: str, reading: ScreenplayReading) -> None:
        doubtful = frozenset(reading.doubtful_lines)
        for index, line in enumerate(reading.lines, 1):
            if line.kind == "scene":
                self.finish_scene()
                self.number += 1
                raw = line.raw.rstrip("\r\n")
                self.paragraphs.append(
                    Paragraph(f"{self.number}　{raw}", screenplay_style="SceneLine")
                )
                self.cast_position = len(self.paragraphs)
                continue
            if self.cast_position is not None and line.speaker is not None:
                self.cast[line.speaker] = None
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
    report = OutputReport(**assembly.report.model_dump())
    report.not_adapted = list(report.not_chosen)
    report.prose_changed = list(ctx.prose_changed)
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
        if section.kind != "script":
            yield section.heading
        yield from (paragraph.text for paragraph in section.body)


class ScreenplayOutput:
    info = OutputInfo(
        id="screenplay",
        inputs=("scenes", "layout", "speakers", "prose_choice"),
        text_format="screenplay",
        capabilities=(),
        formats=("txt", "docx"),
    )

    def report(self, ctx: OutputContext) -> OutputReport:
        settings = ctx.settings
        assert isinstance(settings, ScreenplayLayoutSettings)
        return screenplay_plan(ctx, settings)[2]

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
        first, last = options.first or 1, options.last or len(episodes)
        ranged = options.first is not None or options.last is not None
        if ranged and not 1 <= first <= last <= len(episodes):
            raise invalid_field("query.from", "export_range")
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
                        episode.heading or "",
                        1,
                        body,
                    )
                )
        if unplaced and not ranged:
            sections.append(Section("unplaced", ctx.words["unplaced"], 1, []))
            for episode in unplaced:
                add_episode(pages, episode, settings, ctx.words["missing_text"])
                sections.append(
                    Section("scene", episode.heading or "", 2, pages.take_paragraphs())
                )
        book = publication_for(ctx, settings, sections)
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
