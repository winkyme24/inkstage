from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest
from markdown_it import MarkdownIt
from pydantic import ValidationError

from app.outputs.contracts import ExportOptions, OutputContext, OutputScenes
from app.outputs.headings import authored_number, chinese_number
from app.outputs.registry import file_output
from app.services.output_data import LayoutMark, NovelLayoutSettings
from app.services.scene_assembly import AssemblyReport, AssemblyScene
from app.services.text_markdown import escape_line


def scene(number, text, *, title=None, placed=True):
    return AssemblyScene(UUID(int=number), title or f"Scene {number}", placed, text)


def context(scenes, *, marks=(), settings=None, report=None):
    excluded = {mark.scene_id for mark in marks if mark.left_out}
    return OutputContext(
        UUID(int=201),
        "Example book",
        "zh-CN",
        "novel",
        settings or NovelLayoutSettings(),
        marks,
        OutputScenes(
            tuple(item for item in scenes if item.id not in excluded),
            report or AssemblyReport(),
            tuple(item.id for item in scenes),
            tuple(item.id for item in scenes if item.placed),
        ),
        {
            "unplaced": "Unplaced scenes",
            "missing_text": "【此处缺：{title}】",
            "contents": "Contents",
            "untitled": "Untitled",
        },
    )


@pytest.mark.parametrize(
    ("value", "chinese"),
    [
        (1, "一"),
        (10, "十"),
        (20, "二十"),
        (37, "三十七"),
        (100, "一百"),
        (110, "一百一十"),
        (101, "一百零一"),
        (10002, "一万零二"),
        (120010, "十二万零一十"),
    ],
)
def test_chinese_number_generation_and_author_heading(value, chinese):
    assert chinese_number(value) == chinese
    assert authored_number(f"第{chinese}回　题目", "chapter") == value
    assert authored_number(f"卷{chinese}　题目", "volume") == value


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("第１２章", 12),
        ("第 1　2 章", 12),
        ("第一〇三回", 103),
        ("第一零三回", 103),
        ("第一百十回", 110),
        ("第百十回", 110),
        ("第两百章", 200),
        ("第廿三回", 23),
        ("第卅回", 30),
        ("第壹佰零參回", 103),
        ("第三回合的较量", None),
        ("第一节课", None),
    ],
)
def test_ordinary_authored_number_forms(heading, expected):
    assert authored_number(heading, "chapter") == expected


def test_numbering_reports_unreadable_and_generated_duplicates():
    data = [scene(i, "Body") for i in range(1, 7)]
    ctx = context(
        data,
        marks=tuple(
            LayoutMark(scene_id=item.id, heading=heading)
            for item, heading in zip(
                data[:4], ("第五章", "第三章", "第百百章", "第三回合"), strict=True
            )
        ),
    )
    exported = file_output("novel").render(ctx, "txt", ExportOptions())
    assert [
        (item.scene_id, item.reason, item.expected, item.actual)
        for item in exported.report.heading_numbers
    ] == [
        (data[1].id, "skipped", 6, 3),
        (data[2].id, "unreadable", 4, None),
        (data[5].id, "repeated", 5, 5),
    ]
    assert "第百百章" in exported.content.decode()
    assert authored_number("第一部分", "volume") is None
    assert authored_number("卷一 Introduction", "volume") == 1
    assert NovelLayoutSettings(starting_number=9999).starting_number == 9999
    with pytest.raises(ValidationError):
        NovelLayoutSettings(starting_number=10**100)


def test_first_authored_number_does_not_count_as_a_skip_after_generated_numbers():
    data = [scene(i, "Body") for i in range(1, 4)]
    ctx = context(data, marks=(LayoutMark(scene_id=data[1].id, heading="第五回"),))
    exported = file_output("novel").render(ctx, "txt", ExportOptions())
    assert "第六章" in exported.content.decode()
    assert not exported.report.heading_numbers


def test_contents_report_keeps_a_volume_with_unheaded_opening_text():
    opening = scene(1, "The lamps went out.")
    chapter = scene(2, "The ferry set off.")
    ctx = context(
        [opening, chapter],
        marks=(
            LayoutMark(
                scene_id=opening.id,
                start="volume",
                volume_heading="Volume one",
                heading="",
            ),
            LayoutMark(scene_id=chapter.id, start="chapter", heading="The crossing"),
        ),
    )

    report = file_output("novel").report(ctx)

    assert [item.heading for item in report.contents] == ["", "The crossing"]
    assert [item.volume_id for item in report.contents] == [opening.id, opening.id]
    assert [item.volume_heading for item in report.contents] == [
        "Volume one",
        "Volume one",
    ]
    assert [item.scenes for item in report.contents] == [[opening.id], [chapter.id]]


def test_headings_use_independent_counts_and_keep_exact_author_text():
    data = [scene(i, "Body", title=f"Renamed {i}") for i in range(1, 9)]
    marks = (
        LayoutMark(scene_id=data[0].id, heading="楔子  ", start="chapter"),
        LayoutMark(
            scene_id=data[1].id,
            heading="第三十七回  原题",
            start="volume",
            volume_heading="卷一　原卷",
        ),
        LayoutMark(scene_id=data[2].id, numbered=False, title="尾声", start="chapter"),
        LayoutMark(scene_id=data[4].id, heading="第38章 重题"),
        LayoutMark(scene_id=data[5].id, heading="第42章 跨章"),
        LayoutMark(
            scene_id=data[6].id, start="volume", volume_title="新卷", title="新题"
        ),
        LayoutMark(scene_id=data[7].id, heading="番外"),
    )
    output = file_output("novel").render(
        context(data, marks=marks), "txt", ExportOptions()
    )
    book = output.content.decode()
    assert "\r\n楔子  \r\n" in book
    assert "第三十七回  原题" in book and "Renamed 2" not in book
    assert book.count("卷一　原卷") == 1
    assert "第一卷" not in book
    assert "\r\n尾声\r\n" in book
    assert "第三十八章　Renamed 4" in book
    assert "第二卷　新卷" in book
    assert "第四十三章　新题" in book
    assert "\r\n番外\r\n" in book
    assert [
        (n.reason, n.expected, n.actual) for n in output.report.heading_numbers
    ] == [
        ("repeated", 39, 38),
        ("skipped", 39, 42),
    ]
    start = file_output("novel").render(
        context(
            [scene(1, "Text")],
            settings=NovelLayoutSettings(starting_number=20, numerals="arabic"),
        ),
        "txt",
        ExportOptions(),
    )
    assert "第20章　Scene 1" in start.content.decode()
    bare = file_output("novel").render(
        context(
            [scene(1, "Text")],
            settings=NovelLayoutSettings(chapter_word="none", starting_number=20),
        ),
        "txt",
        ExportOptions(),
    )
    assert "\r\n二十　Scene 1\r\n" in bare.content.decode()


@pytest.mark.parametrize("indent", [False, True])
def test_plain_and_markdown_keep_lines_indents_and_join(indent):
    data = [
        scene(1, "# heading\n1. list\n> quote\n\n    kept\nMixed * _ ` [ < \\"),
        scene(2, "Joined line\n"),
        scene(3, "Last scene"),
    ]
    marks = (
        LayoutMark(scene_id=data[1].id, start="continue"),
        LayoutMark(scene_id=data[2].id, start="join"),
    )
    ctx = context(
        data,
        marks=marks,
        settings=NovelLayoutSettings(paragraph_indent=indent, scene_break="mark"),
    )
    prefix = "　　" if indent else ""
    output = file_output("novel")
    plain = output.render(ctx, "txt", ExportOptions()).content.decode()
    assert (
        f"{prefix}# heading\r\n{prefix}1. list\r\n{prefix}> quote\r\n\r\n"
        f"    kept\r\n{prefix}Mixed * _ ` [ < \\\r\n{prefix}Joined line\r\n\r\n"
        f"※\r\n{prefix}Last scene\r\n"
    ) in plain
    markdown = output.render(ctx, "markdown", ExportOptions()).content.decode()
    parsed = [token for token in MarkdownIt().parse(markdown) if token.type == "inline"]
    assert [
        "".join(child.content for child in token.children or ()) for token in parsed
    ][2:] == [
        prefix + "# heading",
        prefix + "1. list",
        prefix + "> quote",
        "\u00a0",
        "    kept",
        prefix + "Mixed * _ ` [ < \\",
        prefix + "Joined line",
        "\u00a0",
        "※",
        prefix + "Last scene",
    ]


def test_markdown_titles_and_edge_whitespace_read_back():
    data = [scene(1, "\u3000\t\u2003Edge\t\u3000", title="Generated #")]
    ctx = context(
        data,
        settings=NovelLayoutSettings(title="Book ##"),
        marks=(
            LayoutMark(
                scene_id=data[0].id, start="volume", volume_heading="Volume\t###"
            ),
        ),
    )
    markdown = (
        file_output("novel").render(ctx, "markdown", ExportOptions()).content.decode()
    )
    parsed = [token for token in MarkdownIt().parse(markdown) if token.type == "inline"]
    assert [
        "".join(child.content for child in token.children or ()) for token in parsed
    ] == [
        "Book ##",
        "Volume\t###",
        "第一章　Generated #",
        "\u3000\t\u2003Edge\t\u3000",
    ]


@pytest.mark.parametrize(
    "char",
    list(
        " \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
        "\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000#-+>)\\`*_[<&~9"
    ),
)
def test_markdown_handles_long_runs_at_edges_and_inside_lines(char):
    run = char * 30_000
    assert escape_line("A" + run + "B").endswith("B")
    assert escape_line(run, heading=True)
    assert escape_line(run + ". tail")


def test_report_names_all_issues_and_omitted_characters_without_blocking_export():
    data = [
        scene(1, '甲,乙 "丙" ... 。。。 --\ufffe 𠀀'),
        scene(2, None),
        scene(3, "Unplaced text", placed=False),
        scene(4, "Excluded text"),
    ]
    base_report = AssemblyReport(
        not_chosen=[data[1].id],
        unplaced=[data[2].id],
        draft_differs=[data[0].id],
        unfinished=[data[0].id],
    )
    deleted_id = UUID(int=999)
    marks = (
        LayoutMark(scene_id=data[0].id, heading="第十章"),
        LayoutMark(scene_id=data[3].id, left_out=True),
        LayoutMark(scene_id=deleted_id, start="volume"),
    )
    ctx = context(
        data,
        marks=marks,
        report=base_report,
        settings=NovelLayoutSettings(text_encoding="gb18030", note="Note\uffff"),
    )
    output = file_output("novel")
    download = output.render(ctx, "txt", ExportOptions())
    report = download.report
    assert report == output.report(ctx)
    for key, value in base_report:
        assert getattr(report, key) == value
    assert report.left_out == [data[3].id]
    assert report.stranded_marks == [deleted_id]
    assert report.empty_volumes == [deleted_id]
    assert report.empty_chapters == [data[1].id]
    assert report.heading_numbers == []
    assert [(item.field, item.count) for item in report.removed_characters] == [
        ("note", 1),
        ("text", 1),
    ]
    [punctuation] = report.punctuation
    assert (
        punctuation.half_width,
        punctuation.straight_quotes,
        punctuation.ellipses,
        punctuation.dashes,
    ) == (1, 2, 2, 1)
    assert report.chapters[0].characters == len(data[0].text) - 1
    assert report.characters == report.chapters[0].characters + len(data[2].text)
    book = download.content.decode("gb18030")
    assert "𠀀" in book and "【此处缺：Scene 2】" in book and "Unplaced text" in book
    assert all(text not in book for text in ["Excluded text", "\ufffe", "\uffff"])
    assert book.index("Unplaced scenes") < book.index("Unplaced text")
    assert download.media_type == "text/plain; charset=gb18030"


def test_range_and_split_archive_use_reading_order_without_unplaced_in_ranges():
    data = [
        scene(1, "First body"),
        scene(2, "Second body"),
        scene(3, "Third body"),
        scene(4, "Unplaced body", placed=False),
    ]
    ctx = context(
        data,
        marks=(
            LayoutMark(scene_id=data[0].id, start="volume", volume_heading="A volume"),
        ),
    )
    output = file_output("novel")
    options = ExportOptions(first=2, last=3, split=True)
    download = output.render(ctx, "txt", options)
    assert output.render(ctx, "txt", options).content == download.content
    with ZipFile(BytesIO(download.content)) as archive:
        assert {entry.date_time for entry in archive.infolist()} == {
            (1980, 1, 1, 0, 0, 0)
        }
        assert archive.namelist() == [
            "front-matter.txt",
            "chapter-0002.txt",
            "chapter-0003.txt",
        ]
        front, first, last = [
            archive.read(name).decode() for name in archive.namelist()
        ]
    assert "Example book" in front and "Example book" not in first
    assert "第二章" in first and "Second body" in first
    assert "第三章" in last and "Third body" in last
    assert "First body" not in first and "Unplaced body" not in last
    assert "A volume" in first and "A volume" not in last


def test_extra_spacing_preserves_author_lines_and_boundaries_across_omitted_text():
    data = [
        scene(1, "First\nSecond\n\nThird"),
        scene(2, None),
        scene(3, "Fourth"),
        scene(4, "　 \t"),
    ]
    ctx = context(
        data,
        marks=(
            LayoutMark(scene_id=data[1].id, start="join"),
            LayoutMark(scene_id=data[2].id, start="continue"),
        ),
        settings=NovelLayoutSettings(
            paragraph_indent=False,
            empty_line_between_paragraphs=True,
            missing_text="omit",
        ),
    )
    book = file_output("novel").render(ctx, "txt", ExportOptions())
    assert b"First\r\n\r\nSecond\r\n\r\n\r\nThird\r\n\r\n\r\nFourth" in book.content
    assert "【此处缺".encode() not in book.content
    assert book.report.empty_chapters == [data[3].id]


def test_split_uses_authored_numbers_without_colliding_or_absorbing_unplaced_text():
    data = [scene(i, f"Body {i}", placed=i != 4) for i in range(1, 5)]
    ctx = context(
        data,
        marks=(
            LayoutMark(scene_id=data[0].id, heading="第三十七回"),
            LayoutMark(scene_id=data[1].id, heading="第３７章"),
            LayoutMark(scene_id=data[2].id, heading="尾声"),
        ),
    )
    download = file_output("novel").render(ctx, "txt", ExportOptions(split=True))
    with ZipFile(BytesIO(download.content)) as archive:
        assert archive.namelist() == [
            "front-matter.txt",
            "chapter-0037.txt",
            "chapter-0037-2.txt",
            "unnumbered-0003.txt",
            "unplaced.txt",
        ]
        assert archive.read("unplaced.txt").endswith(b"Body 4\r\n")
