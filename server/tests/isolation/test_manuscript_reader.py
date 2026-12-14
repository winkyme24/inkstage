from io import BytesIO
from struct import pack_into
from typing import Any
from xml.etree.ElementTree import Element
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.core.errors import AppError
from app.services.manuscript_import import chapters, word_archive
from app.services.manuscript_import.chapters import heading_text, plan_chapters
from app.services.manuscript_import.reader import COMPOUND, read_manuscript
from app.services.manuscript_import.reader_data import ImportChoices, characters

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("  ## \t Harbour", ("Harbour", 1)),
        ("#  ", ("", 0)),
        ("# ", ("#", None)),
        ("# Harbour\n", ("Harbour", 0)),
        ("# Harbour\nLater", ("# Harbour\nLater", None)),
    ],
)
def test_markdown_heading_preserves_whitespace_rules(line, expected):
    assert heading_text(line, True) == expected


def test_scene_cut_keeps_text_when_the_quote_lookback_is_exhausted(monkeypatch):
    monkeypatch.setattr(chapters, "MAX_VERSION", 28)
    monkeypatch.setattr(chapters, "MAX_QUOTE_LOOKBACK", 2)
    text = "A voice said, “It is so.”』】）」 Then the lantern went out."
    decoded = read_manuscript(f"Chapter 1 Lantern\n{text}".encode(), "sample.txt", None)
    _, report, scenes, _ = plan_chapters(decoded, ImportChoices())
    assert "".join(scene.text for scene in scenes) == text
    assert len(scenes[0].text) == 28
    assert report.figures.difference == 0


def archive(parts: dict[str, str | bytes]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as output:
        for path, content in parts.items():
            output.writestr(path, content)
    return buffer.getvalue()


def document(body: str, parts: dict[str, str | bytes] | None = None) -> bytes:
    return archive(
        {
            "[Content_Types].xml": "<Types/>",
            "word/document.xml": (
                f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="urn:sample">'
                f"<w:body>{body}</w:body></w:document>"
            ),
            **(parts or {}),
        }
    )


def paragraph(text: str, properties: str = "") -> str:
    return (
        f'<w:p>{properties}<w:r><w:t xml:space="preserve">'
        f"{escape(text)}</w:t></w:r></w:p>"
    )


def plan(
    payload: str | bytes,
    filename: str = "invented.txt",
    *,
    encoding: Any = None,
    **choices: Any,
):
    data = payload.encode() if isinstance(payload, str) else payload
    parsed = read_manuscript(data, filename, encoding)
    entries, report, chapters, front = plan_chapters(parsed, ImportChoices(**choices))
    assert report.figures.source == report.figures.kept + report.figures.reported
    assert report.entries_with_difference == []
    assert report.difference_outside_entries == 0
    for entry in entries:
        assert entry.figures.source == entry.figures.kept + entry.figures.reported
    return parsed, entries, report, chapters, front


@pytest.mark.parametrize(
    ("content", "parts", "kept", "source", "kind", "reported"),
    [
        (
            '<w:r><w:rPr><w:b/><w:i/><w:u w:val="single"/><w:color w:val="FF0000"/>'
            "</w:rPr><w:t>Bold</w:t></w:r>",
            {},
            "Bold",
            "Bold",
            "emphasis",
            "Bold",
        ),
        (
            '<w:r><w:footnoteReference w:id="1"/></w:r>',
            {
                "word/footnotes.xml": f'<w:footnotes xmlns:w="{W}">'
                '<w:footnote w:id="1">'
                f"{paragraph('Foot')}{paragraph('Words')}</w:footnote></w:footnotes>"
            },
            "",
            "FootWords",
            "footnote",
            "Foot\nWords",
        ),
        (
            '<w:r><w:endnoteReference w:id="4"/></w:r>',
            {
                "word/endnotes.xml": f'<w:endnotes xmlns:w="{W}"><w:endnote w:id="4">'
                f"{paragraph('End')}</w:endnote></w:endnotes>"
            },
            "",
            "End",
            "endnote",
            "End",
        ),
        (
            '<w:r><w:commentReference w:id="2"/></w:r>',
            {
                "word/comments.xml": f'<w:comments xmlns:w="{W}"><w:comment w:id="2">'
                f"{paragraph('Margin')}</w:comment></w:comments>"
            },
            "",
            "Margin",
            "comment",
            "Margin",
        ),
        (
            f"<w:tbl><w:tr><w:tc>{paragraph('Cell')}</w:tc>"
            f"<w:tc>{paragraph('Next')}</w:tc></w:tr></w:tbl>",
            {},
            "",
            "CellNext",
            "table",
            "CellNext",
        ),
        (
            '<w:r><w:drawing><a:docPr descr="Alt"/></w:drawing></w:r>',
            {"word/media/image1.png": b"unopened"},
            "",
            "Alt",
            "object",
            "Alt",
        ),
        (
            "<w:r><w:pict><a:shape><w:txbxContent>"
            f"{paragraph('Box')}</w:txbxContent></a:shape></w:pict></w:r>",
            {},
            "",
            "Box",
            "text_box",
            "Box",
        ),
        (
            "<w:ruby><w:rubyBase><w:r><w:t>字</w:t></w:r></w:rubyBase>"
            "<w:rt><w:r><w:t>zì</w:t></w:r></w:rt></w:ruby>",
            {},
            "字",
            "字zì",
            "ruby",
            "zì",
        ),
        (
            "<w:ins><w:r><w:t>New</w:t></w:r></w:ins>"
            "<w:del><w:r><w:delText>Old</w:delText></w:r></w:del>"
            "<w:moveFrom><w:r><w:delText>Moved</w:delText></w:r></w:moveFrom>"
            "<w:moveTo><w:r><w:t>Moved</w:t></w:r></w:moveTo>",
            {},
            "NewMoved",
            "NewOldMovedMoved",
            "deleted_text",
            "Old",
        ),
        (
            "<w:r><w:rPr><w:vanish/></w:rPr><w:t>Hidden</w:t></w:r>",
            {},
            "",
            "Hidden",
            "hidden_text",
            "Hidden",
        ),
        (
            "<w:r><w:t>Line</w:t><w:br/><w:t>Two</w:t></w:r>",
            {},
            "Line\nTwo",
            "LineTwo",
            "manual_break",
            None,
        ),
        (
            '<w:hyperlink w:anchor="destination">'
            "<w:r><w:t>Link</w:t></w:r></w:hyperlink>",
            {},
            "Link",
            "Link",
            "link",
            None,
        ),
        (
            '<w:fldSimple w:instr="Date"><w:r><w:t>Today</w:t></w:r></w:fldSimple>',
            {},
            "Today",
            "DateToday",
            "field_instruction",
            None,
        ),
        (
            '<w:r><w:fldChar w:fldCharType="begin"/><w:instrText>PAGE</w:instrText>'
            '<w:fldChar w:fldCharType="end"/></w:r>',
            {},
            "",
            "PAGE",
            "empty_field",
            None,
        ),
        (
            "<w:r><w:t>Body</w:t></w:r>",
            {"word/header1.xml": "unopened", "word/footer1.xml": "unopened"},
            "Body",
            "Body",
            "header_footer",
            None,
        ),
        (
            "<w:sdt><w:sdtContent><w:r><w:t>Kept</w:t></w:r></w:sdtContent></w:sdt>"
            "<w:future><a:math>Formula</a:math></w:future>",
            {},
            "Kept",
            "KeptFormula",
            "unknown_element",
            "Formula",
        ),
    ],
)
def test_word_reader_accounts_for_each_kind(
    content, parts, kept, source, kind, reported
):
    payload = document(paragraph("第一章 雨") + f"<w:p>{content}</w:p>", parts)
    _, _, report, chapters, _ = plan(payload, "invented.docx")
    assert [chapter.text for chapter in chapters] == [kept]
    assert report.figures.source == len("第一章 雨" + source)
    assert report.figures.kept == len("第一章 雨") + characters(kept)
    finding = next(
        item for item in report.findings if item.kind == kind and item.text == reported
    )
    assert finding.text == reported
    if kind == "header_footer":
        assert {item.place.part for item in report.findings} == set(parts)
    else:
        assert finding.entry_id == 1
        assert finding.place.paragraph == 2
    if kind == "table":
        assert finding.detail == "Cell\nNext"
    if kind == "ruby":
        assert finding.detail == "字"
    if kind == "link":
        assert finding.detail == "destination"
    if kind == "deleted_text":
        assert [item.text for item in report.findings if item.kind == kind] == [
            "Old",
            "Moved",
        ]


def test_controls_report_each_code_point_and_preserve_breaks():
    source = "第一章 风\r\nBefore\vMiddle\fAfter\0\x7f\ufffe\uffff"
    _, _, report, chapters, _ = plan(source)
    assert [chapter.text for chapter in chapters] == ["Before\nMiddle\nAfter"]
    assert report.figures.source == characters(source)
    assert [
        (finding.kind, finding.detail, finding.place.line)
        for finding in report.findings
    ] == [
        ("control_break", "U+000B", 2),
        ("control_break", "U+000C", 2),
        ("control_removed", "U+0000", 2),
        ("control_removed", "U+007F", 2),
        ("control_removed", "U+FFFE", 2),
        ("control_removed", "U+FFFF", 2),
    ]


@pytest.mark.parametrize(
    ("style", "start", "pattern", "prefix"),
    [
        ("decimal", 37, "第%1章", "第37章"),
        ("decimalZero", 1, "%1.", "01."),
        ("chineseCounting", 12, "第%1回", "第十二回"),
        ("chineseCountingThousand", 101, "%1", "一百零一"),
        ("upperLetter", 27, "%1", "AA"),
        ("lowerLetter", 2, "%1", "b"),
        ("ideographTraditional", 3, "%1", "丙"),
        ("japaneseCounting", 21, "%1", "二十一"),
        ("japaneseCounting", 101, "%1", "百一"),
        ("unsupportedSample", 7, "%1", None),
    ],
)
def test_word_automatic_numbering(style, start, pattern, prefix):
    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        f'<w:lvl w:ilvl="0"><w:start w:val="{start}"/><w:numFmt w:val="{style}"/>'
        f'<w:lvlText w:val="{pattern}"/><w:suff w:val="space"/></w:lvl>'
        '</w:abstractNum><w:num w:numId="3"><w:abstractNumId w:val="0"/>'
        "</w:num></w:numbering>"
    )
    attrs = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr></w:pPr>'
    payload = document(paragraph("Sample", attrs), {"word/numbering.xml": numbering})
    _, _, report, chapters, _ = plan(payload, "invented.docx", one_chapter=True)
    added = "" if prefix is None else prefix + " "
    assert report.figures.kept == len("Sample")
    assert report.figures.added == len(added)
    assert chapters[0].text == added + "Sample"
    assert report.findings[0].kind == (
        "undefined_number" if prefix is None else "added_number"
    )


def test_chapter_detection_combines_word_styles_and_literal_headings():
    styles = (
        f'<w:styles xmlns:w="{W}"><w:style w:styleId="Custom">'
        '<w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
        '<w:style w:styleId="TOC1"><w:name w:val="toc 1"/></w:style></w:styles>'
    )
    payload = document(
        paragraph("Chapter 8 TOC", '<w:pPr><w:pStyle w:val="TOC1"/></w:pPr>')
        + paragraph("Bridge", '<w:pPr><w:pStyle w:val="Custom"/></w:pPr>')
        + paragraph("One")
        + paragraph("第九回 雨")
        + paragraph("Two"),
        {"word/styles.xml": styles},
    )
    _, entries, report, chapters, _ = plan(payload, "invented.docx")
    assert [entry.kind for entry in entries] == ["front", "chapter", "chapter"]
    assert [(chapter.heading, chapter.text) for chapter in chapters] == [
        (None, "Chapter 8 TOC"),
        ("Bridge", "One"),
        ("第九回 雨", "Two"),
    ]
    assert report.findings[0].kind == "contents"


def test_run_formatting_inherited_from_word_paragraph_style_is_accounted_for():
    styles = (
        f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr>'
        '<w:color w:val="000000"/></w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:styleId="Sample">'
        "<w:rPr><w:vanish/></w:rPr></w:style></w:styles>"
    )
    payload = document(
        paragraph("Chapter 1")
        + paragraph("Visible")
        + paragraph("Hidden", '<w:pPr><w:pStyle w:val="Sample"/></w:pPr>'),
        {"word/styles.xml": styles},
    )
    _, _, report, chapters, _ = plan(payload, "invented.docx")
    assert chapters[0].text == "Visible\n"
    assert [(item.kind, item.text) for item in report.findings] == [
        ("hidden_text", "Hidden")
    ]


@pytest.mark.parametrize(
    ("filename", "data", "expected"),
    [
        ("sample.txt", COMPOUND, "import.legacy_word"),
        ("sample.wps", b"\xffWPCsample", "import.legacy_word"),
        ("sample.docx", COMPOUND, "import.protected"),
        pytest.param(
            "sample.docx",
            archive({"[Content_Types].xml": "<Types/>"}),
            "import.word_invalid",
            id="missing-document",
        ),
        pytest.param(
            "sample.docx",
            archive({"unrelated.txt": "safe"}),
            "import.word_invalid",
            id="unrelated-file",
        ),
    ],
)
def test_unsupported_or_incomplete_files(filename, data, expected):
    with pytest.raises(AppError) as refused:
        read_manuscript(data, filename, None)
    assert refused.value.code == expected


@pytest.mark.parametrize("xml", word_archive.SELF_TEST_DOCUMENTS)
def test_unsafe_xml_is_refused(xml):
    with pytest.raises(AppError) as refused:
        read_manuscript(document("", {"word/document.xml": xml}), "sample.docx", None)
    assert refused.value.code == "import.word_invalid"


def test_reader_self_test_disables_only_word(monkeypatch, caplog):
    assert word_archive.reader_safe()
    word_archive.reader_safe.cache_clear()
    try:
        monkeypatch.setattr(word_archive, "parse_xml", lambda _: Element("unexpected"))
        with pytest.raises(AppError) as refused:
            read_manuscript(document(paragraph("Invented")), "sample.docx", None)
        assert refused.value.code == "import.reader_unsafe"
        assert "Invented" not in caplog.text
        assert read_manuscript(b"Sample", "sample.txt", None).blocks[0].text == "Sample"
        assert read_manuscript(b"# Sample", "sample.md", None).kind == "markdown"
    finally:
        word_archive.reader_safe.cache_clear()


def test_word_archive_counts_expanded_bytes_and_part_count(monkeypatch):
    payload = bytearray(document(paragraph("x" * 3000)))
    # The permitted Word part claims it has only one uncompressed byte in both headers.
    with ZipFile(BytesIO(payload)) as zipped:
        offset = zipped.getinfo("word/document.xml").header_offset
    central = payload.rfind(b"PK\x01\x02")
    pack_into("<I", payload, offset + 22, 1)
    pack_into("<I", payload, central + 24, 1)
    with monkeypatch.context() as limits:
        limits.setattr(word_archive, "MAX_EXPANDED", 512)
        with pytest.raises(AppError) as refused:
            read_manuscript(bytes(payload), "sample.docx", None)
        assert refused.value.code == "import.word_limits"
    monkeypatch.setattr(word_archive, "MAX_PARTS", 2)
    with pytest.raises(AppError) as refused:
        read_manuscript(document("", {"word/media/unopened": ""}), "sample.docx", None)
    assert refused.value.code == "import.word_limits"


@pytest.mark.parametrize(
    ("codec", "text", "requested", "expected"),
    [
        ("utf-8-sig", "楔子\n窗旁", None, "utf-8"),
        ("utf-16", "楔子\n窗旁", None, "utf-16"),
        ("utf-16-le", "楔子\n窗旁", "utf-16", "utf-16"),
        ("utf-16-be", "楔子\n窗旁", "utf-16-be", "utf-16-be"),
        ("gb18030", "楔子\n窗旁𠀀", None, "gb18030"),
        ("big5", "楔子\n窗邊", "big5", "big5"),
    ],
)
def test_text_encodings(codec, text, requested, expected):
    decoded, _, _, chapters, _ = plan(text.encode(codec), encoding=requested)
    assert decoded.encoding == expected
    assert [chapters[0].heading, chapters[0].text] == text.splitlines()


def test_markdown_chapters_section_choices_and_custom_marker():
    text = (
        "# 第一卷\n## 第一章 风\n  Opening\n### Lower style\n（甲） ordinary\n"
        "（一） Section\nBody\n## Chapter 2\nEnd"
    )
    _, _, report, chapters, _ = plan(text, "sample.md")
    assert [chapter.heading for chapter in chapters] == ["第一章 风", "Chapter 2"]
    assert chapters[0].volume_heading == "第一卷"
    assert (
        chapters[0].text
        == "  Opening\n### Lower style\n（甲） ordinary\n（一） Section\nBody"
    )
    assert report.sections_inside_chapters == 2
    assert [
        (item.place.line, item.text, item.characters)
        for item in report.findings
        if item.kind == "markdown_marker"
    ] == [(1, "# ", 2), (2, "## ", 3), (8, "## ", 3)]
    _, _, report, chapters, _ = plan(text, "sample.md", sections_as_chapters=True)
    assert [chapter.heading for chapter in chapters] == [
        "第一章 风",
        "Lower style",
        "（一） Section",
        "Chapter 2",
    ]
    assert report.sections_inside_chapters == 0
    _, _, _, chapters, _ = plan("1.\nFirst\n二、\nSecond")
    assert [chapter.heading for chapter in chapters] == ["1.", "二、"]
    _, _, _, chapters, _ = plan("Fence\nOne\nFence\nTwo", marker="Fence")
    assert [chapter.heading for chapter in chapters] == ["Fence", "Fence"]
    _, _, _, chapters, _ = plan(text, "sample.md", one_chapter=True)
    assert chapters[0].text == text and chapters[0].heading is None


@pytest.mark.parametrize("front", ["scene", "front_matter", "omit"])
@pytest.mark.parametrize("volume", ["scene", "prepend", "omit"])
def test_contents_front_and_volume_entry_placements(front, volume):
    text = (
        "Preface\nChapter 1 Cloud\n\nChapter 2 Wind\n第一卷\nEpigraph\n\n"
        "Chapter 1 Cloud\nBody\nChapter 2 Wind\nEnd"
    )
    _, entries, report, chapters, matter = plan(
        text,
        entries=[{"id": 1, "placement": front}, {"id": 2, "placement": volume}],
    )
    assert [entry.kind for entry in entries] == [
        "front",
        "volume_head",
        "chapter",
        "chapter",
    ]
    preface = "Preface\nChapter 1 Cloud\n\nChapter 2 Wind"
    assert matter == ([preface] if front == "front_matter" else [])
    assert any(chapter.text == preface for chapter in chapters) == (front == "scene")
    assert any(chapter.text == "Epigraph\n" for chapter in chapters) == (
        volume == "scene"
    )
    assert chapters[-2].text == ("Epigraph\n\nBody" if volume == "prepend" else "Body")
    volume_start = chapters[-3] if volume == "scene" else chapters[-2]
    assert volume_start.volume_heading == "第一卷"
    if volume == "scene":
        assert volume_start.heading is None and not volume_start.numbered
    assert {item.entry_id for item in report.findings if item.kind == "excluded"} == {
        entry for entry, choice in [(1, front), (2, volume)] if choice == "omit"
    }


def test_heading_correction_and_merge_keep_original_words_accounted():
    _, _, report, chapters, _ = plan(
        "第一卷\n第一章 云\n  First\nChapter 2 Wind\nSecond\nChapter 3 Away\nThird",
        entries=[
            {"id": 1, "heading": "第一章 新", "volume_heading": "第一卷 新"},
            {"id": 2, "merge": True},
            {"id": 3, "placement": "omit"},
        ],
    )
    assert [
        (chapter.volume_heading, chapter.heading, chapter.text) for chapter in chapters
    ] == [("第一卷 新", "第一章 新", "  First\nChapter 2 Wind\nSecond")]
    assert report.figures.added == len("第一章 新第一卷 新")
    assert [
        item.text for item in report.findings if item.kind == "corrected_heading"
    ] == ["第一卷", "第一章 云"]
    assert [
        (item.text, item.characters)
        for item in report.findings
        if item.kind == "excluded"
    ] == [("Chapter 3 Away", len("Chapter 3 AwayThird"))]


def test_omitting_every_chapter_of_a_volume_reports_the_volume_heading():
    text = "第一卷\n第一章 云\nBody\nChapter 2 Wind\nMore"
    _, _, report, chapters, _ = plan(
        text,
        entries=[{"id": 1, "placement": "omit"}, {"id": 2, "placement": "omit"}],
    )
    assert chapters == []
    assert report.figures.kept == 0
    assert report.figures.reported == characters(text)
    assert report.findings[0].text == "第一卷\n第一章 云"


def test_long_chapter_and_paragraph_are_split_without_losing_characters():
    heading = "第十二回 夜"
    body = " " * 2 + "\n\n".join(["句" * 12_000] * 3)
    _, _, report, chapters, _ = plan(heading + "\n" + body)
    assert [chapter.continuation for chapter in chapters] == [False, True]
    assert chapters[0].heading == heading and chapters[1].heading is None
    assert "\n".join(chapter.text for chapter in chapters) == body
    assert not report.findings
    first = "句" * 29_000 + "。"
    _, _, report, chapters, _ = plan(heading + "\n" + first + "另" * 4000)
    assert chapters[0].text == first and chapters[1].text == "另" * 4000
    assert [item.kind for item in report.findings] == ["paragraph_cut"]


def test_word_list_abstract_counters_and_start_override():
    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0"><w:start w:val="2"/><w:lvlText w:val="%1"/>'
        '<w:suff w:val="space"/></w:lvl></w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="0"/></w:num>'
        '<w:num w:numId="3"><w:abstractNumId w:val="0"/>'
        '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="4"/></w:lvlOverride>'
        "</w:num></w:numbering>"
    )
    payload = document(
        "".join(numbered_para("Sample", num, 0) for num in (1, 2, 3, 3, 1, 2)),
        {"word/numbering.xml": numbering},
    )
    _, _, report, chapters, _ = plan(payload, "sample.docx", one_chapter=True)
    assert chapters[0].text.splitlines() == [
        f"{number} Sample" for number in (2, 3, 4, 5, 4, 5)
    ]
    assert report.figures.added == 12


def numbered_para(text, num, level):
    return paragraph(
        text,
        f'<w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{num}"/>'
        "</w:numPr></w:pPr>",
    )


def test_word_list_without_start_begins_at_zero():
    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0"><w:lvlText w:val="%1"/><w:suff w:val="space"/>'
        '</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>'
        "</w:num></w:numbering>"
    )
    payload = document(
        numbered_para("Sample", 1, 0) * 2, {"word/numbering.xml": numbering}
    )
    _, _, _, chapters, _ = plan(payload, "sample.docx", one_chapter=True)
    assert chapters[0].text == "0 Sample\n1 Sample"


def test_word_list_level_restart_and_legal_numbering():
    def level(index, format, pattern, other=""):
        return (
            f'<w:lvl w:ilvl="{index}"><w:start w:val="1"/><w:numFmt w:val="{format}"/>'
            f'<w:lvlText w:val="{pattern}"/><w:suff w:val="space"/>{other}</w:lvl>'
        )

    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        + level(0, "upperLetter", "%1")
        + level(1, "lowerLetter", "%1.%2")
        + level(2, "lowerLetter", "%1.%2.%3", "<w:isLgl/>")
        + level(3, "decimal", "%4", '<w:lvlRestart w:val="0"/>')
        + level(4, "decimal", "%5", '<w:lvlRestart w:val="1"/>')
        + '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>'
        "</w:num></w:numbering>"
    )
    payload = document(
        "".join(
            numbered_para("X", 1, index)
            for index in (0, 1, 1, 2, 2, 3, 4, 0, 2, 1, 2, 3, 4)
        ),
        {"word/numbering.xml": numbering},
    )
    _, _, _, chapters, _ = plan(payload, "sample.docx", one_chapter=True)
    assert [line.split()[0] for line in chapters[0].text.splitlines()] == [
        "A",
        "A.a",
        "A.b",
        "1.2.1",
        "1.2.2",
        "1",
        "1",
        "B",
        "2.1.1",
        "B.a",
        "2.1.1",
        "2",
        "1",
    ]


def test_legacy_encodings_name_unreadable_units_and_mark():
    samples = "～￥‧﹑¯⊕⊙∕﹨￠￡裏"
    # HKSCS encodes a Cantonese character absent from the Windows Big5 table.
    hkscs = "𨋢"
    payload = (
        ("Chapter 1\n" + samples).encode("cp950")
        + hkscs.encode("big5hkscs")
        + b"\xff!\xff"
    )
    _, _, report, chapters, _ = plan(payload, encoding="big5")
    assert chapters[0].text == samples + hkscs + "!"
    assert [
        (item.kind, item.detail, item.place.line, item.place.column, item.characters)
        for item in report.findings
    ] == [
        ("encoding_unreadable", "FF", 2, len(samples) + 2, 1),
        ("encoding_unreadable", "FF", 2, len(samples) + 4, 1),
    ]
    payload = "\ufeffChapter 1\n风".encode("gb18030") + b"\x80"
    _, _, report, chapters, _ = plan(payload, encoding="gb18030")
    assert chapters[0].text == "风€"
    assert [(item.kind, item.place.line) for item in report.findings] == [
        ("encoding_mark", 1),
        ("encoding_replacement", 2),
    ]


@pytest.mark.parametrize(
    "sentence",
    [
        "第三回他来的时候，天已经黑了。",
        "第二回合，木剑更快……",
        "后记得把门关上……",
        "番外的客人不多。",
        "引子弹的人走了。",
        "第一部分银子已经送到。",
        "第二章“你问什么？”",
        "第九回 " + "长" * 40,
        "序言, 这可不是一封信！",
    ],
)
def test_doubtful_heading_is_reported_and_retained(sentence):
    _, entries, report, chapters, _ = plan(f"Chapter 1 Dawn\n{sentence}\nEnd")
    assert len(entries) == 1
    assert chapters[0].text == f"{sentence}\nEnd"
    assert [
        (finding.kind, finding.place.line, finding.characters)
        for finding in report.findings
    ] == [
        ("doubtful_heading", 2, 0),
    ]


def test_contents_leaves_last_heading_and_markdown_title_separate():
    _, _, report, chapters, _ = plan("Chapter 1 List\nChapter 2 Main\nBody")
    assert [(row.heading, row.text) for row in chapters] == [
        (None, "Chapter 1 List"),
        ("Chapter 2 Main", "Body"),
    ]
    assert report.findings[0].place.line == 1
    text = "# Book\n## Chapter 1 Dawn\nStory\n## Chapter 2 Dusk\nEnd"
    _, _, _, chapters, _ = plan(text, "sample.md")
    assert [row.heading for row in chapters] == [
        None,
        "Chapter 1 Dawn",
        "Chapter 2 Dusk",
    ]
    assert chapters[0].text == "Book"
    text = (
        "第一卷 Dawn\n第一章 Start\n第二章 End\n"
        "第一卷 Dawn\n第一章 Start\nStory\n第二章 End\nDone"
    )
    _, _, report, chapters, _ = plan(text)
    assert [row.volume_heading for row in chapters] == [None, "第一卷 Dawn", None]
    assert [item.place.line for item in report.findings if item.kind == "contents"] == [
        1,
        2,
        3,
    ]


@pytest.mark.parametrize("marker", [None, "Chapter 1 Dawn"])
def test_contents_with_only_first_heading_repeated(marker):
    text = "Contents\nChapter 1 Dawn\nChapter 2 Dusk\n\nChapter 1 Dawn\nStory"
    _, _, report, chapters, _ = plan(text, marker=marker)
    assert [row.heading for row in chapters] == [None, "Chapter 1 Dawn"]
    assert chapters[1].text == "Story"
    assert [item.place.line for item in report.findings if item.kind == "contents"] == [
        2,
        3,
    ]


@pytest.mark.parametrize("punctuation_first", [False, True])
@pytest.mark.parametrize("dialogue_before", [False, True])
def test_book_sequence_recovers_300_headings_in_each_style(
    punctuation_first, dialogue_before
):
    from app.outputs.headings import chinese_number

    lines, expected, false_lines = [], [], []
    for volume, punctuation in enumerate((punctuation_first, not punctuation_first), 1):
        lines.append(f"第{volume}卷")
        for number in range(1, 301):
            label = str(number) if dialogue_before else chinese_number(number)
            title = f"第{label}章"
            title += (
                (" 船在哪儿？", " 快开灯！", " 风停了吗？")[number % 3]
                if punctuation
                else "渡船"
            )
            lines.extend((title, "船靠了岸。"))
            expected.append(title)
            if number in {10, 11, 12, 13, 14, 15, 16, 17}:
                false_lines.append(
                    (
                        "第三回他来的时候，天已经黑了。",
                        "第二回合，木剑更快……",
                        "后记得把门关上……",
                        "番外的客人不多。",
                        "引子弹的人走了。",
                        "第一卷、第三卷都不见了",
                        "第三回他记得清清楚楚，",
                        "尾声 渐渐听不见了",
                    )[number - 10]
                )
                lines.insert(len(lines) - int(dialogue_before), false_lines[-1])
    _, _, report, chapters, _ = plan("\n".join(lines))
    assert [chapter.heading for chapter in chapters] == expected
    assert [
        chapter.volume_heading for chapter in chapters if chapter.volume_heading
    ] == ["第1卷", "第2卷"]
    assert [
        line
        for chapter in chapters
        for line in chapter.text.splitlines()
        if line != "船靠了岸。"
    ] == false_lines
    assert not any(finding.kind == "contents" for finding in report.findings)
    assert report.figures.difference == 0


@pytest.mark.parametrize("separator", [" ", "：", "，", ""])
def test_300_chapters_with_missing_repeated_swapped_and_misprinted_numbers(separator):
    numbers = list(range(1, 302))
    numbers.remove(31)
    numbers[59] = 60
    numbers[80], numbers[81] = numbers[81], numbers[80]
    numbers[120] = 989
    dialogue = (
        "第三回他来的时候，天已经黑了。",
        "第二回合，木剑更快……",
        "第七十章“你问什么？”",
    )
    titles = [
        f"第{number}章{separator}渡船{index}？" for index, number in enumerate(numbers)
    ]
    source = "\n".join(line for title in titles for line in (title, *dialogue))

    _, _, report, chapters, _ = plan(source)
    headers = [chapter.heading for chapter in chapters]
    if separator:
        assert headers == titles
        rejected = set()
    else:
        assert len(headers) == 298
        rejected = set(titles) - set(headers)
        assert titles[120] in rejected
        assert len(rejected.intersection(titles[80:82])) == 1
    assert set(headers).isdisjoint(dialogue)
    assert [
        line
        for chapter in chapters
        for line in chapter.text.splitlines()
        if line in dialogue
    ] == list(dialogue) * 300
    assert {
        line
        for chapter in chapters
        for line in chapter.text.splitlines()
        if line in titles
    } == rejected
    assert {
        "chapter_number_gap",
        "chapter_number_repeated",
        "chapter_number_out_of_order",
    } <= {item.kind for item in report.findings}
    assert report.figures.difference == 0


def test_chapter_restarts_and_empty_chapters_have_their_own_headings():
    source = "\n".join(
        f"第{volume}卷\n楔子\nOpening\n第一章\nFirst\n第二章\n第三章\nLast"
        for volume in range(1, 4)
    )
    _, _, report, chapters, _ = plan(source)
    assert [chapter.heading for chapter in chapters] == [
        "楔子",
        "第一章",
        "第二章",
        "第三章",
    ] * 3
    assert not any(item.kind == "contents" for item in report.findings)


@pytest.mark.parametrize("word", [False, True])
def test_only_heading_separators_are_reported_and_left_out_of_scenes(word):
    lines = [
        "第一卷",
        "",
        "",
        "第一章 Start",
        "  ",
        "",
        "  Opening",
        "第二章 End",
        "",
        "Closing",
        "",
    ]
    if word:
        payload = document("".join(map(paragraph, lines)))
        name = "sample.docx"
    else:
        payload = "\n".join(lines)
        name = "sample.txt"
    _, entries, report, chapters, _ = plan(payload, name)
    assert [(chapter.volume_heading, chapter.heading) for chapter in chapters] == [
        ("第一卷", "第一章 Start"),
        (None, "第二章 End"),
    ]
    assert [chapter.text for chapter in chapters] == ["\n  Opening", "Closing\n"]
    assert [entry.first_line for entry in entries] == ["  Opening", "Closing"]
    assert [
        (item.place.paragraph if word else item.place.line, item.characters)
        for item in report.findings
        if item.kind == "heading_separator"
    ] == [(2, 0), (3, 0), (5, 2), (9, 0)]
    assert report.figures.reported == 2
    assert report.figures.difference == 0


def test_numbering_can_continue_across_volumes_with_a_single_heading():
    source = "第一卷\n第三十六章 Wind\nFirst\n第二卷\n第三十七章渡船？\nLast"
    _, _, report, chapters, _ = plan(source)
    assert [chapter.heading for chapter in chapters] == [
        "第三十六章 Wind",
        "第三十七章渡船？",
    ]
    assert report.figures.difference == 0


def test_doubtful_punctuation_does_not_break_the_numbering_evidence():
    source = (
        "第十三章开门？\nBody\n第十四章渡船！\nBody\n"
        "第十五章 雨夜，灯灭。\nBody\n第十六章回家？\nBody\n第十七章起风了！\nBody"
    )
    _, _, report, chapters, _ = plan(source)
    assert [chapter.heading for chapter in chapters] == [
        "第十三章开门？",
        "第十四章渡船！",
        "第十六章回家？",
        "第十七章起风了！",
    ]
    assert {(item.kind, item.place.line) for item in report.findings} == {
        ("doubtful_heading", 5),
        ("chapter_number_gap", 7),
    }
    assert "第十五章 雨夜，灯灭。" in chapters[1].text


def test_word_paragraph_can_be_promoted_and_a_doubtful_line_overridden():
    source = document(
        paragraph("Opening") + paragraph("第三回，雨停了。") + paragraph("End")
    )
    _, _, _, chapters, _ = plan(
        source,
        "sample.docx",
        doubtful_headings="heading",
        headings=[
            {"part": "word/document.xml", "paragraph": 1, "heading": True},
            {"part": "word/document.xml", "paragraph": 2, "heading": False},
        ],
    )
    assert [(item.heading, item.text) for item in chapters] == [
        ("Opening", "第三回，雨停了。\nEnd")
    ]


def test_word_alternatives_prefer_known_choice_and_report_other_words(monkeypatch):
    from app.services.manuscript_import import word_reader

    markup = (
        f'<w:p><w:r><mc:AlternateContent xmlns:mc="{word_reader.MC[1:-1]}">'
        "<mc:Choice><w:t>New branch</w:t></mc:Choice>"
        "<mc:Fallback><w:t>New branch plus old words</w:t></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )
    payload = document(markup)
    _, _, report, chapters, _ = plan(payload, "sample.docx")
    assert chapters[0].text == "New branch"
    assert [(item.kind, item.text) for item in report.findings] == [
        ("alternate_content", " plus old words")
    ]
    assert report.figures.source == len("New branch plus old words")
    assert report.figures.difference == 0

    original = word_reader.WordReader.inline

    def ignore_report(self, context, node):
        if node.tag != word_reader.ALTERNATE_TEXT:
            original(self, context, node)

    monkeypatch.setattr(word_reader.WordReader, "inline", ignore_report)
    _, report, _, _ = plan_chapters(
        read_manuscript(payload, "sample.docx", None), ImportChoices()
    )
    assert report.figures.difference == len(" plus old words")


def test_word_alternatives_fallback_and_newer_only_text_box():
    from app.services.manuscript_import.word_reader import MC

    markup = (
        f'<w:p><w:r><mc:AlternateContent xmlns:mc="{MC[1:-1]}">'
        "<mc:Choice><w:drawing/></mc:Choice>"
        "<mc:Fallback><w:t>Fallback words</w:t></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
        f'<w:p><w:r><mc:AlternateContent xmlns:mc="{MC[1:-1]}">'
        f"<mc:Choice><w:drawing><w:txbxContent>{paragraph('New box')}"
        "</w:txbxContent></w:drawing></mc:Choice>"
        "<mc:Fallback><w:pict/></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )
    _, _, report, chapters, _ = plan(document(markup), "sample.docx")
    assert chapters[0].text == "Fallback words\n"
    assert [item.text for item in report.findings if item.kind == "text_box"] == [
        "New box"
    ]
    assert report.figures.difference == 0


def test_page_break_preceding_styled_heading_is_reported():
    markup = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:br w:type="page"/><w:t>Chapter 2 Dusk</w:t></w:r></w:p>'
        + paragraph("Story")
    )
    _, _, report, chapters, _ = plan(document(markup), "sample.docx")
    assert chapters[0].heading == "Chapter 2 Dusk"
    assert chapters[0].title == "Dusk"
    assert any(item.kind == "heading_break" for item in report.findings)
    assert report.figures.difference == 0


def test_word_symbols_bullets_and_black_ink():
    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="&#xF06C;"/>'
        '<w:suff w:val="space"/><w:rPr><w:rFonts w:ascii="Wingdings"/></w:rPr>'
        '</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>'
        "</w:num></w:numbering>"
    )
    markup = (
        numbered_para("Sample", 1, 0)
        + '<w:p><w:r><w:rPr><w:color w:val="000000"/></w:rPr>'
        "<w:t>A</w:t><w:noBreakHyphen/><w:t>B</w:t>"
        '<w:sym w:font="Symbol" w:char="F0B7"/><w:sym w:font="Unknown" w:char="F0AA"/>'
        "</w:r></w:p>"
    )
    _, _, report, chapters, _ = plan(
        document(markup, {"word/numbering.xml": numbering}),
        "sample.docx",
        one_chapter=True,
    )
    assert chapters[0].text == "● Sample\nA‑B•"
    assert [(item.kind, item.detail, item.characters) for item in report.findings] == [
        ("added_number", None, 0),
        ("undefined_symbol", "Unknown: F0AA", 1),
    ]


def test_word_unclosed_field_alternate_box_deleted_mark_and_heading_break():
    box = f"<w:pict><w:txbxContent>{paragraph('Box')}</w:txbxContent></w:pict>"
    markup = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>Heading</w:t><w:br/><w:t>Line</w:t></w:r></w:p>"
        "<w:p><w:pPr><w:rPr><w:del/></w:rPr></w:pPr>"
        "<w:r><w:t>Join </w:t></w:r></w:p>"
        + paragraph("me")
        + "<w:p><w:pPr><w:rPr><w:del/></w:rPr></w:pPr>"
        "<w:del><w:r><w:delText>Gone</w:delText></w:r></w:del></w:p>"
        '<w:p><w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        f"<mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>"
        "</mc:AlternateContent><w:t>Next</w:t></w:r></w:p>"
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/><w:instrText>FIELD</w:instrText>'
        "<w:t>After</w:t></w:r></w:p>"
    )
    _, _, report, chapters, _ = plan(document(markup), "sample.docx")
    assert chapters[0].heading == "Heading Line"
    assert chapters[0].text.startswith("Join me\nNext")
    assert [item.text for item in report.findings if item.kind == "text_box"] == ["Box"]
    assert any(
        item.text == "After" and item.place.paragraph == 6 for item in report.findings
    )
    assert any(item.kind == "heading_break" for item in report.findings)
    assert any(
        item.kind == "empty_field" and item.place.paragraph == 6
        for item in report.findings
    )


@pytest.mark.parametrize("length", [29_997, 29_999])
def test_forced_cut_keeps_closing_quote_with_sentence_and_names_paragraph(length):
    text = "一" * length + "。」" + "二" * 30
    _, _, report, chapters, _ = plan(f"Chapter 1\nLead\n{text}")
    assert "".join(chapter.text for chapter in chapters[1:]) == text
    assert all(not chapter.text.startswith("」") for chapter in chapters)
    assert [
        item.place.line for item in report.findings if item.kind == "paragraph_cut"
    ] == [3]


def test_word_element_cap_names_complexity(monkeypatch):
    assert word_archive.reader_safe()
    monkeypatch.setattr(word_archive, "MAX_ELEMENTS", 5)
    with pytest.raises(AppError) as failure:
        read_manuscript(
            document(paragraph("One") + paragraph("Two")), "sample.docx", None
        )
    assert failure.value.code == "import.word_complexity"
    assert failure.value.params == {"limit": 5}


def test_word_element_budget_covers_all_parts(monkeypatch):
    assert word_archive.reader_safe()
    monkeypatch.setattr(word_archive, "MAX_ELEMENTS", 9)
    payload = document(
        paragraph("Sample"), {"word/styles.xml": "<styles><a/><b/><c/><d/></styles>"}
    )
    with pytest.raises(AppError) as failure:
        read_manuscript(payload, "sample.docx", None)
    assert failure.value.code == "import.word_complexity"
    assert failure.value.params == {"limit": 9}


def test_word_depth_cap_names_nesting(monkeypatch):
    assert word_archive.reader_safe()
    monkeypatch.setattr(word_archive, "MAX_DEPTH", 3)
    with pytest.raises(AppError) as failure:
        read_manuscript(document(paragraph("Sample")), "sample.docx", None)
    assert failure.value.code == "import.word_depth"
    assert failure.value.params == {"limit": 3}
