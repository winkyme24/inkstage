from io import BytesIO
from struct import pack_into
from typing import Any
from xml.etree.ElementTree import Element
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.core.errors import AppError
from app.services.manuscript_import import word_archive
from app.services.manuscript_import.chapters import plan_chapters
from app.services.manuscript_import.data import ImportChoices, characters
from app.services.manuscript_import.reader import COMPOUND, read_manuscript

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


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
        (
            "sample.docx",
            archive({"[Content_Types].xml": "<Types/>"}),
            "import.word_invalid",
        ),
        ("sample.docx", archive({"unrelated.txt": "safe"}), "import.word_invalid"),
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
    assert [chapter.heading for chapter in chapters] == ["## 第一章 风", "## Chapter 2"]
    assert chapters[0].volume_heading == "# 第一卷"
    assert (
        chapters[0].text
        == "  Opening\n### Lower style\n（甲） ordinary\n（一） Section\nBody"
    )
    assert report.sections_inside_chapters == 2
    _, _, report, chapters, _ = plan(text, "sample.md", sections_as_chapters=True)
    assert [chapter.heading for chapter in chapters] == [
        "## 第一章 风",
        "### Lower style",
        "（一） Section",
        "## Chapter 2",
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
