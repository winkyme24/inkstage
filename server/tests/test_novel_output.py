from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest

from app.outputs.contracts import ExportOptions, OutputContext
from app.outputs.headings import authored_number, chinese_number
from app.outputs.registry import file_output
from app.services.output_data import LayoutMark, NovelLayoutSettings
from app.services.scene_assembly import Assembly, AssemblyReport, AssemblyScene


def scene(number, text, *, title=None, placed=True):
    return AssemblyScene(UUID(int=number), title or f"Scene {number}", placed, text)


def context(scenes, *, marks=(), settings=None, report=None):
    return OutputContext(
        UUID(int=200),
        UUID(int=201),
        "Example book",
        "novel",
        settings or NovelLayoutSettings(),
        marks,
        Assembly(
            scenes, report or AssemblyReport(), {item.id: item.title for item in scenes}
        ),
        "Unplaced scenes",
        "Contents",
        "Untitled",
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
        ("skipped", 1, 37),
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
    assert (
        f"{prefix}\\# heading\n\n{prefix}1\\. list\n\n{prefix}\\> quote\n\n\u00a0\n\n"
        in markdown
    )
    assert "&#32;&#32;&#32;&#32;kept" in markdown
    assert f"{prefix}Mixed \\* \\_ \\` \\[ \\< \\\\\n\n{prefix}Joined line" in markdown
    assert f"Joined line\n\n\u00a0\n\n※\n\n{prefix}Last scene" in markdown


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
    assert report.heading_numbers[0].reason == "skipped"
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
    download = output.render(ctx, "txt", ExportOptions(first=2, last=3, split=True))
    with ZipFile(BytesIO(download.content)) as archive:
        assert archive.namelist() == ["chapter-0001.txt", "chapter-0002.txt"]
        first, last = [archive.read(name).decode() for name in archive.namelist()]
    assert "第二章" in first and "Second body" in first
    assert "第三章" in last and "Third body" in last
    assert "First body" not in first and "Unplaced body" not in last
    assert "A volume" in first and "A volume" not in last


def test_extra_paragraph_spacing_does_not_expand_existing_empty_lines():
    ctx = context(
        [scene(1, "First\nSecond\n\nThird"), scene(2, None)],
        settings=NovelLayoutSettings(
            paragraph_indent=False,
            empty_line_between_paragraphs=True,
            missing_text="omit",
        ),
    )
    book = file_output("novel").render(ctx, "txt", ExportOptions())
    assert b"First\r\n\r\nSecond\r\n\r\nThird" in book.content
    assert "【此处缺".encode() not in book.content
    assert book.report.empty_chapters == [UUID(int=2)]
