from io import BytesIO
from xml.etree.ElementTree import Element, fromstring
from zipfile import ZIP_STORED, ZipFile

import pytest

from app.outputs.contracts import ExportOptions
from app.outputs.registry import file_output
from app.services.output_data import LayoutMark, NovelLayoutSettings
from tests.test_novel_output import context, scene

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
H = {"h": "http://www.w3.org/1999/xhtml"}
NCX = {"n": "http://www.daisy.org/z3986/2005/ncx/"}
OPF = {"o": "http://www.idpf.org/2007/opf"}


def word_attr(name: str) -> str:
    return f"{{{W['w']}}}{name}"


def word_text(element: Element) -> str:
    parts = []
    for node in element.iter():
        if node.tag == word_attr("t"):
            parts.append(node.text or "")
        elif node.tag == word_attr("tab"):
            parts.append("\t")
        elif node.tag == word_attr("br"):
            parts.append("\n")
    return "".join(parts)


def word_styles(paragraph: Element) -> str:
    style = paragraph.find("w:pPr/w:pStyle", W)
    assert style is not None
    return style.attrib[word_attr("val")]


def _bodies(archive: ZipFile, fmt: str) -> list[tuple[str, bool]]:
    if fmt == "docx":
        document = fromstring(archive.read("word/document.xml"))
        return [
            (word_text(paragraph), word_styles(paragraph) == "BodyIndent")
            for paragraph in document.findall("w:body/w:p", W)
            if word_styles(paragraph) in {"Normal", "BodyIndent", "SceneBreak"}
        ]
    chapter = fromstring(archive.read("EPUB/chapter-0001.xhtml"))
    return [
        (p.text or "", p.get("class") == "indent")
        for p in chapter.findall("h:body/h:p", H)
    ]


@pytest.mark.parametrize("fmt", ["docx", "epub"])
@pytest.mark.parametrize("indent", [True, False])
def test_paragraph_round_trip_at_continuation_and_invalid_characters(fmt, indent):
    stored = [
        "开头\U00020000🙂<&>「。」  ",
        "",
        "\u3000\u3000普通",
        "\u3000\u3000\u3000\u3000深缩进",
        " \t混合",
        "",
        "下一段<字>&\t",
        "去掉\ufffe\uffff\x7f\x85\x0b结尾",
        "",
    ]
    first = scene(1, "\n".join(stored[:6]))
    second = scene(2, "\n".join(stored[6:]))
    ctx = context(
        [first, second],
        marks=(LayoutMark(scene_id=second.id, start="continue"),),
        settings=NovelLayoutSettings(paragraph_indent=indent, scene_break="mark"),
    )
    renderer = file_output("novel")
    rendered = renderer.render(ctx, fmt, ExportOptions())
    assert renderer.render(ctx, fmt, ExportOptions()).content == rendered.content
    with ZipFile(BytesIO(rendered.content)) as archive:
        assert {entry.date_time for entry in archive.infolist()} == {
            (1980, 1, 1, 0, 0, 0)
        }
        for name in archive.namelist():
            if name.endswith((".xml", ".xhtml", ".rels", ".ncx", ".opf")):
                fromstring(archive.read(name))
        native = _bodies(archive, fmt)
        assert len(native) == len(stored)
        assert [flag for _, flag in native] == [
            indent,
            False,
            indent,
            indent,
            False,
            False,
            indent,
            indent,
            False,
        ]
        if indent:
            assert native[2][0] == "普通"
            assert native[3][0] == "\u3000\u3000深缩进"
        restored = [
            "\u3000\u3000" + value if styled and index in {2, 3} else value
            for index, (value, styled) in enumerate(native)
        ]
    stored[-2] = "去掉结尾"
    assert restored == stored
    report = renderer.report(ctx)
    assert report == rendered.report
    assert [
        (item.scene_id, item.field, item.count) for item in report.removed_characters
    ] == [(second.id, "text", 5)]
    assert report.characters == sum(map(len, stored)) + 7


@pytest.mark.parametrize(
    ("scene_break", "lines"),
    [
        ("empty_line", ["首段", "", "次段"]),
        ("mark", ["首段", "※", "次段"]),
        ("none", ["首段", "次段"]),
    ],
)
def test_joined_scenes_use_only_the_selected_separator(scene_break, lines):
    first, second = scene(1, "首段"), scene(2, "次段")
    ctx = context(
        [first, second],
        marks=(LayoutMark(scene_id=second.id, start="join"),),
        settings=NovelLayoutSettings(scene_break=scene_break),
    )
    renderer = file_output("novel")
    for fmt in ("docx", "epub"):
        rendered = renderer.render(ctx, fmt, ExportOptions())
        with ZipFile(BytesIO(rendered.content)) as archive:
            assert [text for text, _ in _bodies(archive, fmt)] == lines
            if scene_break == "mark" and fmt == "docx":
                doc = fromstring(archive.read("word/document.xml"))
                assert [
                    word_text(p)
                    for p in doc.findall("w:body/w:p", W)
                    if word_styles(p) == "SceneBreak"
                ] == ["※"]
            elif scene_break == "mark":
                chapter = fromstring(archive.read("EPUB/chapter-0001.xhtml"))
                assert chapter.find(".//h:p[@class='center']", H).text == "※"


def _volumes(page_break=True):
    scenes = [scene(number, f"正文{number}") for number in (1, 2, 3, 4)]
    return context(
        scenes,
        marks=(
            LayoutMark(
                scene_id=scenes[1].id,
                start="volume",
                volume_heading="卷一\u3000原卷\t",
                heading="第三十七回  原题\n续题",
            ),
            LayoutMark(scene_id=scenes[3].id, start="chapter", heading="尾声 "),
        ),
        settings=NovelLayoutSettings(
            title="测试书",
            author="试读者",
            synopsis="前言\n\n记事",
            word_chapter_page_break=page_break,
        ),
    )


@pytest.mark.parametrize("page_break", [True, False])
def test_word_contents_styles_and_page_breaks(page_break):
    exported = file_output("novel").render(
        _volumes(page_break), "docx", ExportOptions()
    )
    with ZipFile(BytesIO(exported.content)) as archive:
        assert not any("fonts/" in n for n in archive.namelist())
        document = fromstring(archive.read("word/document.xml"))
        styles = fromstring(archive.read("word/styles.xml"))
    sections = [(p, word_styles(p)) for p in document.findall("w:body/w:p", W)]
    headings = [(p, s) for p, s in sections if s.startswith("Heading")]
    assert [s for _, s in headings] == [
        "Heading1",
        "Heading1",
        "Heading2",
        "Heading2",
        "Heading2",
    ]
    assert [word_text(p) for p, _ in headings][1:] == [
        "卷一\u3000原卷\t",
        "第三十七回  原题\n续题",
        "第三十八章\u3000Scene 3",
        "尾声 ",
    ]
    assert [p.find("w:pPr/w:pageBreakBefore", W) is not None for p, _ in headings] == [
        True,
        True,
        True,
        page_break,
        page_break,
    ]
    links = document.findall(".//w:hyperlink", W)
    names = [
        e.attrib[word_attr("name")] for e in document.findall(".//w:bookmarkStart", W)
    ]
    assert [e.attrib[word_attr("anchor")] for e in links] == names
    assert [word_text(link) for link in links] == [word_text(p) for p, _ in headings]
    assert styles.find(".//w:rFonts", W).attrib[word_attr("eastAsia")] == "宋体"
    assert styles.find(".//w:sz", W).attrib[word_attr("val")] == "24"
    assert styles.find(".//w:spacing", W).attrib[word_attr("line")] == "360"
    assert styles.find(".//w:ind", W).attrib[word_attr("firstLineChars")] == "200"
    assert styles.find(".//w:lang", W).attrib[word_attr("val")] == "zh-CN"
    assert [
        entry.attrib[word_attr("val")] for entry in styles.findall(".//w:outlineLvl", W)
    ] == ["0", "1"]
    assert [word_text(p) for p, _ in sections][:6] == [
        "测试书",
        "试读者",
        "前言",
        "",
        "记事",
        "Contents",
    ]


def test_epub_has_volume_pages_chapter_range_and_both_contents_lists():
    renderer = file_output("novel")
    ctx = _volumes()
    exported = renderer.render(ctx, "epub", ExportOptions(first=3, last=4))
    with ZipFile(BytesIO(exported.content)) as archive:
        first = archive.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == ZIP_STORED
        assert first.extra == b"" and archive.read(first) == b"application/epub+zip"
        nav = fromstring(archive.read("EPUB/nav.xhtml"))
        ncx = fromstring(archive.read("EPUB/toc.ncx"))
        opf = fromstring(archive.read("EPUB/book.opf"))
        pages = [
            "front.xhtml",
            "volume-0001.xhtml",
            "chapter-0002.xhtml",
            "chapter-0003.xhtml",
        ]
        assert [link.attrib["href"] for link in nav.findall(".//h:a", H)] == pages
        assert [
            link.attrib["src"] for link in ncx.findall(".//n:content", NCX)
        ] == pages
        assert [
            item.attrib["idref"] for item in opf.findall("o:spine/o:itemref", OPF)
        ] == [f"page-{i}" for i in range(len(pages))]
        for page in pages:
            node = fromstring(archive.read(f"EPUB/{page}"))
            assert node.attrib["lang"] == "zh-CN"
            assert "第三十七回" not in "".join(node.itertext())
        volume = fromstring(archive.read("EPUB/volume-0001.xhtml"))
        assert volume.find("h:body/h:h1", H).text == "卷一\u3000原卷\t"
        assert volume.findall("h:body/h:p", H) == []
        assert b"text-indent: 2em" in archive.read("EPUB/book.css")
        assert not any("font" in name for name in archive.namelist())
