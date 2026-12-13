import re
from io import BytesIO, StringIO
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile

from app.outputs.publication import XML, Paragraph, Publication, archive_entry
from app.services.text_markdown import file_text

_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_CORE = f"{_PACKAGE}/metadata/core-properties"
_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_RUN_BREAKS = re.compile(r"(\r\n|[\r\n\t])")


def _run(text: str, *, link: bool = False) -> str:
    child = ['<w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr>'] if link else []
    for value in _RUN_BREAKS.split(file_text(text)):
        if value == "\t":
            child.append("<w:tab/>")
        elif value in {"\r\n", "\r", "\n"}:
            child.append("<w:br/>")
        elif value:
            child.append(f'<w:t xml:space="preserve">{escape(value)}</w:t>')
    return f"<w:r>{''.join(child)}</w:r>" if child else ""


def _p(
    content: str,
    *,
    style: str = "Normal",
    new_page: bool = False,
    keep_next: bool = True,
) -> str:
    options = f'<w:pStyle w:val="{style}"/>'
    if not keep_next:
        options += '<w:keepNext w:val="0"/>'
    if new_page:
        options += "<w:pageBreakBefore/>"
    return f"<w:p><w:pPr>{options}</w:pPr>{content}</w:p>"


def _body(paragraph: Paragraph, *, new_page: bool = False) -> str:
    style = paragraph.screenplay_style or (
        "SceneBreak"
        if paragraph.centered
        else "BodyIndent"
        if paragraph.indent
        else "Normal"
    )
    return _p(_run(paragraph.text), style=style, new_page=new_page)


def _relationship(target: str, kind: str, number: int) -> str:
    base = _PACKAGE if kind.startswith("metadata/") else _REL
    return f'<Relationship Id="rId{number}" Type="{base}/{kind}" Target="{target}"/>'


def _relationships(*items: str) -> str:
    return (
        f'{XML}<Relationships xmlns="{_PACKAGE}/relationships">'
        f"{''.join(items)}</Relationships>"
    )


def _style(
    identifier: str,
    name: str,
    *,
    paragraph: str = "",
    run: str = "",
    next_style: str = "",
) -> str:
    based_on = '<w:basedOn w:val="Normal"/>' if identifier != "Normal" else ""
    next_element = f'<w:next w:val="{next_style}"/>' if next_style else ""
    default = ' w:default="1"' if identifier == "Normal" else ""
    return (
        f'<w:style w:type="paragraph" w:styleId="{identifier}"{default}>'
        f'<w:name w:val="{name}"/>{based_on}{next_element}<w:pPr>{paragraph}</w:pPr>'
        f"<w:rPr>{run}</w:rPr></w:style>"
    )


def _styles(language: str, *, screenplay: bool = False) -> str:
    tag = quoteattr(language)
    font = (
        '<w:rFonts w:ascii="SimSun" w:hAnsi="SimSun" w:eastAsia="宋体"/>'
        '<w:sz w:val="24"/><w:szCs w:val="24"/>'
        f"<w:lang w:val={tag} w:eastAsia={tag}/>"
    )
    center = '<w:jc w:val="center"/>'
    script_styles = (
        (
            _style("SceneLine", "Scene Line", paragraph="<w:keepNext/>", run="<w:b/>"),
            _style("CastLine", "Cast Line", paragraph="<w:keepNext/>"),
            _style("Action", "Action"),
            _style("Speech", "Speech", paragraph='<w:ind w:left="360"/>'),
            _style(
                "VoiceOver",
                "Voice-over",
                paragraph='<w:ind w:left="360"/>',
                run="<w:i/>",
            ),
            _style("Direction", "Direction", paragraph=center),
        )
        if screenplay
        else ()
    )
    return "".join(
        (
            f'{XML}<w:styles xmlns:w="{_WORD}"><w:docDefaults>'
            f"<w:rPrDefault><w:rPr>{font}</w:rPr></w:rPrDefault></w:docDefaults>",
            _style(
                "Normal",
                "Normal",
                paragraph=(
                    '<w:spacing w:before="0" w:after="0"'
                    ' w:line="360" w:lineRule="auto"/>'
                ),
            ),
            _style(
                "BodyIndent",
                "Body Indent",
                paragraph='<w:ind w:firstLine="480" w:firstLineChars="200"/>',
            ),
            _style("SceneBreak", "Scene Break", paragraph=center),
            _style("Title", "Title", paragraph=center, run='<w:b/><w:sz w:val="44"/>'),
            _style("Author", "Author", paragraph=center),
            _style("TOCHeading", "TOC Heading", run='<w:b/><w:sz w:val="32"/>'),
            *(
                _style(
                    f"Heading{level}",
                    f"heading {level}",
                    paragraph=f'<w:keepNext/><w:outlineLvl w:val="{level - 1}"/>',
                    run=f'<w:b/><w:sz w:val="{size}"/>',
                    next_style="Normal",
                )
                for level, size in ((1, 36), (2, 30))
            ),
            _style("TOC1", "toc 1"),
            _style(
                "TOC2", "toc 2", paragraph='<w:ind w:left="480" w:leftChars="200"/>'
            ),
            *script_styles,
            '<w:style w:type="character" w:styleId="Hyperlink">'
            '<w:name w:val="Hyperlink"/><w:rPr><w:color w:val="0563C1"/>'
            '<w:u w:val="single"/></w:rPr></w:style>',
            "</w:styles>",
        )
    )


def _document(book: Publication) -> str:
    output = StringIO()
    output.write(f'{XML}<w:document xmlns:w="{_WORD}"><w:body>')
    output.write(_p(_run(book.title), style="Title"))
    if book.author:
        output.write(_p(_run(book.author), style="Author"))
    for index, paragraph in enumerate(book.front):
        output.write(_body(paragraph, new_page=index == 0))
    has_contents = book.form == "novel" or any(
        s.kind == "chapter" for s in book.sections
    )
    if has_contents:
        output.write(_p(_run(book.contents_heading), style="TOCHeading", new_page=True))
    for index, section in enumerate(book.sections, 1):
        if not has_contents or section.heading is None:
            continue
        label = _run(book.label(section.heading), link=True)
        output.write(
            _p(
                f'<w:hyperlink w:anchor="Section{index}" w:history="1">'
                f"{label}</w:hyperlink>",
                style=f"TOC{section.level}",
            )
        )
    after_volume = False
    for index, section in enumerate(book.sections, 1):
        if section.heading is None:
            for offset, paragraph in enumerate(section.body):
                output.write(
                    _body(
                        paragraph,
                        new_page=offset == 0
                        and (section.kind == "script" or index == 1),
                    )
                )
            after_volume = False
            continue
        is_volume = section.kind == "volume"
        new_page = (
            index == 1
            or is_volume
            or after_volume
            or (section.kind in {"chapter", "unplaced"} and book.chapter_page_break)
        )
        output.write(
            _p(
                f'<w:bookmarkStart w:id="{index}" w:name="Section{index}"/>'
                f'{_run(section.heading)}<w:bookmarkEnd w:id="{index}"/>',
                style=f"Heading{section.level}",
                new_page=new_page,
                keep_next=not is_volume,
            )
        )
        for paragraph in section.body:
            output.write(_body(paragraph))
        after_volume = is_volume
    output.write(
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"'
        ' w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>'
    )
    return output.getvalue()


def write_word(book: Publication) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive_entry(
            archive,
            "[Content_Types].xml",
            f'{XML}<Types xmlns="{_PACKAGE}/content-types">'
            '<Default Extension="rels"'
            ' ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml"'
            f' ContentType="{_MIME}.document.main+xml"/>'
            f'<Override PartName="/word/styles.xml" ContentType="{_MIME}.styles+xml"/>'
            '<Override PartName="/word/settings.xml"'
            f' ContentType="{_MIME}.settings+xml"/>'
            '<Override PartName="/docProps/core.xml"'
            ' ContentType="application/vnd.openxmlformats-package.core-properties+xml"'
            "/></Types>",
        )
        archive_entry(
            archive,
            "_rels/.rels",
            _relationships(
                _relationship("word/document.xml", "officeDocument", 1),
                _relationship("docProps/core.xml", "metadata/core-properties", 2),
            ),
        )
        archive_entry(
            archive,
            "docProps/core.xml",
            f'{XML}<cp:coreProperties xmlns:cp="{_CORE}" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{escape(file_text(book.title))}</dc:title>"
            f"<dc:creator>{escape(file_text(book.author))}</dc:creator>"
            f"<dc:language>{escape(book.language)}</dc:language></cp:coreProperties>",
        )
        archive_entry(
            archive,
            "word/_rels/document.xml.rels",
            _relationships(
                _relationship("styles.xml", "styles", 1),
                _relationship("settings.xml", "settings", 2),
            ),
        )
        archive_entry(
            archive,
            "word/settings.xml",
            f'{XML}<w:settings xmlns:w="{_WORD}"><w:compat>'
            '<w:compatSetting w:name="compatibilityMode"'
            ' w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'
            "</w:compat></w:settings>",
        )
        archive_entry(
            archive,
            "word/styles.xml",
            _styles(book.language, screenplay=book.form == "screenplay"),
        )
        archive_entry(archive, "word/document.xml", _document(book))
    return buffer.getvalue()
