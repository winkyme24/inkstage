import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from io import BytesIO, StringIO
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from app.core.errors import AppError
from app.outputs.contracts import (
    DOCX_MEDIA_TYPE,
    EPUB_MEDIA_TYPE,
    ChapterLength,
    ContentsChapter,
    ExportOptions,
    FileFormat,
    OutputContext,
    OutputInfo,
    OutputReport,
    PunctuationNotice,
    RemovedCharacters,
    RenderedOutput,
)
from app.outputs.epub import write_epub
from app.outputs.headings import HeadingCounter
from app.outputs.publication import Paragraph, Publication, Section, paragraphs
from app.outputs.word import write_word
from app.services.entity_data import invalid_field
from app.services.output_data import LayoutMark, NovelLayoutSettings, ReadingScene
from app.services.output_grouping import chapters
from app.services.scene_assembly import AssemblyScene
from app.services.text_markdown import (
    escape_line,
    file_text,
    invalid_file_character_count,
    markdown_paragraphs,
    text_lines,
)

_HAN = r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_HALF_WIDTH = re.compile(rf"(?<={_HAN})[,.?!:;()]|[,.?!:;()](?={_HAN})")


@dataclass
class NovelChapter:
    id: UUID
    heading: str | None
    volume: tuple[UUID, str] | None
    number: int | None
    scenes: list[AssemblyScene] = field(default_factory=list)


@dataclass(frozen=True)
class NovelPlan:
    chapters: list[NovelChapter]
    unplaced: list[AssemblyScene]
    report: OutputReport

    def selection(
        self, ctx: OutputContext, options: ExportOptions
    ) -> tuple[int, list[NovelChapter], list[AssemblyScene], OutputReport]:
        if options.first_scene is not None or options.last_scene is not None:
            if (
                options.first_scene is None
                or options.last_scene is None
                or options.first is not None
                or options.last is not None
            ):
                raise invalid_field("query.first_scene", "export_range")
            indices = {chapter.id: i for i, chapter in enumerate(self.chapters, 1)}
            first = indices.get(options.first_scene)
            last = indices.get(options.last_scene)
            if first is None or last is None or first > last:
                raise AppError("export.range_changed", 409)
        else:
            if options.first is None and options.last is None:
                return 1, self.chapters, self.unplaced, self.report
            first = options.first if options.first is not None else 1
            last = options.last if options.last is not None else len(self.chapters)
            if not 1 <= first <= last <= len(self.chapters):
                raise invalid_field("query.from", "export_range")
        selected = self.chapters[first - 1 : last]
        ids = {scene.id for chapter in selected for scene in chapter.scenes}
        volume_ids = {chapter.volume[0] for chapter in selected if chapter.volume}
        report = self.report
        lengths = report.chapters[first - 1 : last]
        assert ctx.assembly is not None
        positions = {scene: i for i, scene in enumerate(ctx.assembly.placed_ids)}
        start = positions[selected[0].id] if first > 1 else 0
        stop = (
            positions[self.chapters[last].id]
            if last < len(self.chapters)
            else len(positions)
        )
        return (
            first,
            selected,
            [],
            OutputReport(
                layout_revision=report.layout_revision,
                missing_text=report.missing_text,
                not_chosen=[scene for scene in report.not_chosen if scene in ids],
                draft_differs=[scene for scene in report.draft_differs if scene in ids],
                unfinished=[scene for scene in report.unfinished if scene in ids],
                left_out=[
                    scene
                    for scene in report.left_out
                    if start <= positions.get(scene, -1) < stop
                ],
                empty_chapters=[
                    scene for scene in report.empty_chapters if scene in ids
                ],
                heading_numbers=[
                    row
                    for row in report.heading_numbers
                    if row.scene_id in ids
                    or (row.kind == "volume" and row.scene_id in volume_ids)
                ],
                punctuation=[row for row in report.punctuation if row.scene_id in ids],
                removed_characters=[
                    row
                    for row in report.removed_characters
                    if row.scene_id is None
                    or row.scene_id in ids
                    or (row.field == "volume_heading" and row.scene_id in volume_ids)
                ],
                chapters=lengths,
                contents=report.contents[first - 1 : last],
                characters=sum(row.characters for row in lengths),
            ),
        )


def analyse(ctx: OutputContext) -> NovelPlan:
    settings = ctx.settings
    assert isinstance(settings, NovelLayoutSettings)
    assembly = ctx.assembly
    assert assembly is not None
    report = OutputReport(
        **assembly.report.model_dump(),
        layout_revision=ctx.layout_revision,
        missing_text=settings.missing_text,
    )
    marks = {mark.scene_id: mark for mark in ctx.marks}
    scenes = assembly.scenes
    groups = chapters(
        [ReadingScene(scene.id, scene.title) for scene in scenes if scene.placed],
        marks,
        "novel",
    )
    live_ids = set(assembly.live_ids)
    report.left_out = [
        scene_id
        for scene_id in assembly.live_ids
        if (mark := marks.get(scene_id)) and mark.left_out
    ]
    report.stranded_marks = [
        mark.scene_id
        for mark in ctx.marks
        if mark.scene_id not in live_ids
        and (
            mark.start in {"chapter", "volume"}
            or (
                mark.start is None
                and any(
                    value is not None
                    for value in (mark.heading, mark.title, mark.numbered)
                )
            )
        )
    ]
    report.empty_volumes = [
        mark.scene_id
        for mark in ctx.marks
        if mark.start == "volume" and mark.scene_id not in groups
    ]

    def check_text(value: str, field_name: str, scene_id: UUID | None = None) -> int:
        removed = invalid_file_character_count(value)
        if removed:
            report.removed_characters.append(
                RemovedCharacters(field=field_name, scene_id=scene_id, count=removed)
            )
        return len(value) - removed

    for name, value in (
        ("title", settings.title if settings.title is not None else ctx.project_name),
        ("author", settings.author),
        ("synopsis", settings.synopsis),
        ("note", settings.note),
        *(("imported_front_matter", text) for text in settings.imported_front_matter),
    ):
        check_text(value, name)

    chapter_count = HeadingCounter(
        "chapter", settings.chapter_word, settings.numerals, settings.starting_number
    )
    volume_count = HeadingCounter("volume", settings.volume_word, settings.numerals, 1)
    volumes: dict[UUID, tuple[UUID, str]] = {}
    by_id: dict[UUID, NovelChapter] = {}
    lengths: dict[UUID, int] = {}
    has_text: set[UUID] = set()
    unplaced: list[AssemblyScene] = []
    for scene in scenes:
        mark = marks.get(scene.id)
        if mark and mark.left_out:
            continue
        length = 0
        if scene.text is not None:
            length = check_text(scene.text, "text", scene.id)
            report.characters += length
            counts = PunctuationNotice(
                scene_id=scene.id,
                half_width=sum(1 for _ in _HALF_WIDTH.finditer(scene.text)),
                straight_quotes=scene.text.count('"') + scene.text.count("'"),
                ellipses=scene.text.count("...") + scene.text.count("。。。"),
                dashes=scene.text.count("--"),
            )
            if (
                counts.half_width
                or counts.straight_quotes
                or counts.ellipses
                or counts.dashes
            ):
                report.punctuation.append(counts)
        if not scene.placed:
            check_text(scene.title, "scene_title", scene.id)
            unplaced.append(scene)
            continue
        group = groups[scene.id]
        if group.first == scene.id:
            if group.volume == scene.id and mark:
                volume_heading, _ = volume_count.heading(
                    scene.id,
                    mark.volume_heading,
                    mark.volume_title or scene.title,
                    mark.volume_numbered,
                    report.heading_numbers,
                )
                check_text(volume_heading, "volume_heading", scene.id)
                volumes[scene.id] = (scene.id, volume_heading)
            heading, number = None, None
            if mark is None or mark.heading != "":
                heading, number = chapter_count.heading(
                    scene.id,
                    mark.heading if mark else None,
                    (mark.title if mark else None) or scene.title,
                    mark.numbered if mark else None,
                    report.heading_numbers,
                )
                check_text(heading, "chapter_heading", scene.id)
            by_id[scene.id] = NovelChapter(
                scene.id,
                heading,
                volumes.get(group.volume) if group.volume is not None else None,
                number,
            )
            lengths[scene.id] = 0
        by_id[group.first].scenes.append(scene)
        lengths[group.first] += length
        if scene.text is not None and file_text(scene.text).strip():
            has_text.add(group.first)
        if scene.text is None and settings.missing_text == "placeholder":
            check_text(scene.title, "scene_title", scene.id)
    report.empty_chapters = [scene_id for scene_id in by_id if scene_id not in has_text]
    report.chapters = [
        ChapterLength(scene_id=scene_id, characters=length)
        for scene_id, length in lengths.items()
    ]
    report.contents = [
        ContentsChapter(
            scene_id=chapter.id,
            heading=file_text(chapter.heading or ""),
            volume_id=chapter.volume[0] if chapter.volume else None,
            volume_heading=file_text(chapter.volume[1])
            if chapter.volume is not None and chapter.volume[1] is not None
            else None,
            scenes=[scene.id for scene in chapter.scenes],
        )
        for chapter in by_id.values()
    ]
    return NovelPlan(list(by_id.values()), unplaced, report)


class BookWriter:
    def __init__(self, format: FileFormat, settings: NovelLayoutSettings) -> None:
        self.markdown = format == "markdown"
        self.settings = settings
        self.buffer = StringIO()
        self.started = False
        self.previous_paragraph = False

    def add(self, lines: Iterable[str], separator: str) -> None:
        for line in lines:
            if self.started:
                self.buffer.write(separator)
            self.started = True
            self.buffer.write(line)

    def heading(self, heading: str, level: int) -> None:
        lines = text_lines(file_text(heading))
        if self.markdown:
            self.add(
                [
                    f"{'#' * level} {escape_line(lines[0], heading=True)}",
                    *markdown_paragraphs_tail(lines),
                ],
                "\n\n",
            )
        else:
            self.add(["\r\n".join(lines)], "\r\n\r\n")
        self.previous_paragraph = False

    def text(self, text: str, *, indent: bool) -> None:
        if self.markdown:
            self.add(markdown_paragraphs(text, indent=indent), "\n\n")
        else:
            for line in text_lines(file_text(text)):
                prefix = (
                    "\u3000\u3000" if indent and line and not line[0].isspace() else ""
                )
                add_space = (
                    bool(line)
                    and self.previous_paragraph
                    and self.settings.empty_line_between_paragraphs
                )
                self.add([prefix + line], "\r\n\r\n" if add_space else "\r\n")
                if line:
                    self.previous_paragraph = True

    def break_scene(self) -> None:
        scene_break = self.settings.scene_break
        if scene_break == "mark":
            self.text("※", indent=False)
            self.previous_paragraph = False
        elif scene_break == "empty_line":
            self.text("", indent=False)

    def finish(self) -> bytes:
        newline = "\n" if self.markdown else "\r\n"
        encoding = "utf-8" if self.markdown else self.settings.text_encoding
        return (self.buffer.getvalue() + newline).encode(encoding)


def markdown_paragraphs_tail(lines: list[str]) -> Iterable[str]:
    if len(lines) > 1:
        yield from markdown_paragraphs("\n".join(lines[1:]))


class NovelOutput:
    info = OutputInfo(
        id="novel",
        inputs=("scenes", "layout"),
        text_format="prose",
        capabilities=(),
        formats=("txt", "markdown", "docx", "epub"),
    )

    def report(
        self, ctx: OutputContext, options: ExportOptions | None = None
    ) -> OutputReport:
        return analyse(ctx).selection(ctx, options or ExportOptions())[3]

    def render(
        self, ctx: OutputContext, format: FileFormat, options: ExportOptions
    ) -> RenderedOutput:
        plan = analyse(ctx)
        settings = ctx.settings
        assert isinstance(settings, NovelLayoutSettings)
        first, chapters_to_export, unplaced, report = plan.selection(ctx, options)
        marks = {mark.scene_id: mark for mark in ctx.marks}
        if options.split:
            if format != "txt":
                raise invalid_field("query.split", "export_format")
            archive = BytesIO()
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as files:
                files.writestr(
                    "front-matter.txt", render_book(ctx, format, [], [], marks=marks)
                )
                previous_volume = None
                names: dict[int, int] = {}
                for index, chapter in enumerate(chapters_to_export, first):
                    if chapter.number is None:
                        name = f"unnumbered-{index:04}"
                    else:
                        occurrence = names.get(chapter.number, 0) + 1
                        names[chapter.number] = occurrence
                        name = f"chapter-{chapter.number:04}"
                        if occurrence > 1:
                            name += f"-{occurrence}"
                    files.writestr(
                        f"{name}.txt",
                        render_book(
                            ctx,
                            format,
                            [chapter],
                            [],
                            marks=marks,
                            front=False,
                            previous_volume=previous_volume,
                        ),
                    )
                    previous_volume = chapter.volume[0] if chapter.volume else None
                if unplaced:
                    files.writestr(
                        "unplaced.txt",
                        render_book(
                            ctx, format, [], unplaced, marks=marks, front=False
                        ),
                    )
            return RenderedOutput(
                archive.getvalue(), "application/zip", "novel.zip", report
            )
        if format in {"docx", "epub"}:
            book = publication(ctx, chapters_to_export, unplaced, marks)
            if format == "docx":
                return RenderedOutput(
                    write_word(book),
                    DOCX_MEDIA_TYPE,
                    "novel.docx",
                    report,
                )
            return RenderedOutput(
                write_epub(book), EPUB_MEDIA_TYPE, "novel.epub", report
            )
        media = (
            "text/markdown; charset=utf-8"
            if format == "markdown"
            else f"text/plain; charset={settings.text_encoding}"
        )
        filename = "novel.md" if format == "markdown" else "novel.txt"
        return RenderedOutput(
            render_book(ctx, format, chapters_to_export, unplaced, marks=marks),
            media,
            filename,
            report,
        )


def publication(
    ctx: OutputContext,
    selected: list[NovelChapter],
    unplaced: list[AssemblyScene],
    marks: dict[UUID, LayoutMark],
) -> Publication:
    settings = ctx.settings
    assert isinstance(settings, NovelLayoutSettings)
    sections: list[Section] = []
    last_volume = None
    for chapter in selected:
        if chapter.volume is not None and chapter.volume[0] != last_volume:
            last_volume, heading = chapter.volume
            sections.append(Section("volume", heading, 1, []))
        body = []
        for separate, text, indent in chapter_texts(
            settings, marks, chapter, ctx.words["missing_text"]
        ):
            if separate and settings.scene_break == "empty_line":
                body.append(Paragraph(""))
            elif separate and settings.scene_break == "mark":
                body.append(Paragraph("※", centered=True))
            body.extend(paragraphs(text, indent=indent))
        sections.append(
            Section("chapter", chapter.heading, 2 if chapter.volume else 1, body)
        )
    if unplaced:
        sections.append(Section("unplaced", ctx.words["unplaced"], 1, []))
        sections.extend(
            Section(
                "scene",
                scene.title,
                2,
                paragraphs(scene.text, indent=settings.paragraph_indent)
                if scene.text is not None
                else [],
            )
            for scene in unplaced
        )
    front = [
        paragraph
        for text in (settings.synopsis, settings.note, *settings.imported_front_matter)
        if text
        for paragraph in paragraphs(text)
    ]
    return Publication(
        ctx.project_id,
        ctx.form,
        ctx.writing_language,
        settings.title if settings.title is not None else ctx.project_name,
        settings.author,
        front,
        sections,
        ctx.words["contents"],
        ctx.words["untitled"],
        settings.word_chapter_page_break,
    )


def chapter_texts(
    settings: NovelLayoutSettings,
    marks: dict[UUID, LayoutMark],
    chapter: NovelChapter,
    placeholder: str,
) -> Iterable[tuple[bool, str, bool]]:
    written = needs_break = False
    for scene in chapter.scenes:
        mark = marks.get(scene.id)
        needs_break |= written and (mark is None or mark.start != "continue")
        text = scene.text
        if text is None:
            if settings.missing_text == "omit":
                continue
            text = placeholder.format(title=scene.title)
        yield needs_break, text, settings.paragraph_indent and scene.text is not None
        written = True
        needs_break = False


def render_book(
    ctx: OutputContext,
    format: FileFormat,
    selected: list[NovelChapter],
    unplaced: list[AssemblyScene],
    *,
    marks: dict[UUID, LayoutMark],
    front: bool = True,
    previous_volume: UUID | None = None,
) -> bytes:
    settings = ctx.settings
    assert isinstance(settings, NovelLayoutSettings)
    writer = BookWriter(format, settings)
    if front:
        writer.heading(
            settings.title if settings.title is not None else ctx.project_name, 1
        )
        for text in (
            settings.author,
            settings.synopsis,
            settings.note,
            *settings.imported_front_matter,
        ):
            if text:
                writer.text(text, indent=False)
    last_volume = previous_volume
    for chapter in selected:
        if chapter.volume is not None and chapter.volume[0] != last_volume:
            last_volume, heading = chapter.volume
            writer.heading(heading, 2)
        if chapter.heading is not None:
            writer.heading(chapter.heading, 3 if chapter.volume else 2)
        for separate, text, indent in chapter_texts(
            settings, marks, chapter, ctx.words["missing_text"]
        ):
            if separate:
                writer.break_scene()
            writer.text(text, indent=indent)
    if unplaced:
        writer.heading(ctx.words["unplaced"], 2)
        for scene in unplaced:
            writer.heading(scene.title, 3)
            if scene.text is not None:
                writer.text(scene.text, indent=settings.paragraph_indent)
    return writer.finish()
