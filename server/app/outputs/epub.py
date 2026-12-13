from dataclasses import dataclass, field
from io import BytesIO
from uuid import NAMESPACE_URL, uuid5
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_STORED, ZipFile

from app.outputs.publication import XML, Paragraph, Publication, archive_entry
from app.services.text_markdown import file_text

_XHTML = "http://www.w3.org/1999/xhtml"
_EPUB = "http://www.idpf.org/2007/ops"
_OPF = "http://www.idpf.org/2007/opf"
_NCX = "http://www.daisy.org/z3986/2005/ncx/"
_DC = "http://purl.org/dc/elements/1.1/"
_CSS = """body { font-family: SimSun, "Songti SC", serif; line-height: 1.5; }
h1, h2, p { white-space: pre-wrap; tab-size: 4; }
p { margin: 0; }
.indent { text-indent: 2em; }
.empty { min-height: 1.5em; }
.center { text-align: center; }
"""


@dataclass
class Page:
    name: str
    label: str
    children: list["Page"] = field(default_factory=list)


def _xml(root: Element) -> str:
    return XML + tostring(root, encoding="unicode")


def _xhtml(title: str, language: str) -> tuple[Element, Element]:
    root = Element(
        "html",
        {"xmlns": _XHTML, "xmlns:epub": _EPUB, "lang": language, "xml:lang": language},
    )
    head = SubElement(root, "head")
    SubElement(head, "title").text = title
    SubElement(head, "link", rel="stylesheet", href="book.css", type="text/css")
    return root, SubElement(root, "body")


def _paragraphs(parent: Element, paragraphs: list[Paragraph]) -> None:
    for paragraph in paragraphs:
        element = SubElement(parent, "p")
        if paragraph.centered:
            element.set("class", "center")
        elif paragraph.indent:
            element.set("class", "indent")
        elif not paragraph.text:
            element.set("class", "empty")
        element.text = paragraph.text
        if not paragraph.text.strip():
            SubElement(element, "br")


def _nav(entries: list[Page], contents: str, language: str) -> str:
    root, body = _xhtml(contents, language)
    nav = SubElement(body, "nav", {"epub:type": "toc", "id": "toc"})
    SubElement(nav, "h1").text = contents

    def add(parent: Element, pages: list[Page]) -> None:
        listing = SubElement(parent, "ol")
        for page in pages:
            item = SubElement(listing, "li")
            SubElement(item, "a", href=page.name).text = page.label
            if page.children:
                add(item, page.children)

    add(nav, entries)
    return _xml(root)


def _ncx(entries: list[Page], title: str, identifier: str, language: str) -> str:
    root = Element("ncx", {"xmlns": _NCX, "version": "2005-1", "xml:lang": language})
    head = SubElement(root, "head")
    SubElement(head, "meta", name="dtb:uid", content=identifier)
    SubElement(
        head,
        "meta",
        name="dtb:depth",
        content="2" if any(page.children for page in entries) else "1",
    )
    SubElement(head, "meta", name="dtb:totalPageCount", content="0")
    SubElement(head, "meta", name="dtb:maxPageNumber", content="0")
    SubElement(SubElement(root, "docTitle"), "text").text = title
    order = 0

    def add(parent: Element, pages: list[Page]) -> None:
        nonlocal order
        for page in pages:
            order += 1
            point = SubElement(
                parent, "navPoint", id=f"nav-{order}", playOrder=str(order)
            )
            SubElement(SubElement(point, "navLabel"), "text").text = page.label
            SubElement(point, "content", src=page.name)
            add(point, page.children)

    add(SubElement(root, "navMap"), entries)
    return _xml(root)


def _package(book: Publication, pages: list[Page], title: str, identifier: str) -> str:
    root = Element(
        "package", {"xmlns": _OPF, "unique-identifier": "book-id", "version": "3.0"}
    )
    metadata = SubElement(root, "metadata", {"xmlns:dc": _DC})
    SubElement(metadata, "dc:identifier", id="book-id").text = identifier
    SubElement(metadata, "dc:title").text = title
    SubElement(metadata, "dc:language").text = book.language
    author = file_text(book.author)
    if author.strip():
        SubElement(metadata, "dc:creator").text = author
    # EPUB requires this field. A fixed epoch keeps the export reproducible.
    SubElement(
        metadata, "meta", property="dcterms:modified"
    ).text = "1980-01-01T00:00:00Z"
    manifest = SubElement(root, "manifest")
    for identifier_, path, mime in (
        ("ncx", "toc.ncx", "application/x-dtbncx+xml"),
        ("css", "book.css", "text/css"),
    ):
        SubElement(
            manifest, "item", {"id": identifier_, "href": path, "media-type": mime}
        )
    SubElement(
        manifest,
        "item",
        {
            "id": "nav",
            "href": "nav.xhtml",
            "media-type": "application/xhtml+xml",
            "properties": "nav",
        },
    )
    spine = SubElement(root, "spine", toc="ncx")
    for index, page in enumerate(pages):
        item = f"page-{index}"
        SubElement(
            manifest,
            "item",
            {"id": item, "href": page.name, "media-type": "application/xhtml+xml"},
        )
        SubElement(spine, "itemref", idref=item)
    return _xml(root)


def write_epub(book: Publication) -> bytes:
    buffer = BytesIO()
    identifier = (
        f"urn:uuid:{uuid5(NAMESPACE_URL, f'inkstage:{book.project_id}:{book.form}')}"
    )
    title = book.label(book.title)
    front = Page("front.xhtml", title)
    pages = [front]
    entries = [front]
    with ZipFile(buffer, "w") as archive:
        archive_entry(
            archive, "mimetype", "application/epub+zip", compression=ZIP_STORED
        )
        archive_entry(
            archive,
            "META-INF/container.xml",
            f'{XML}<container version="1.0"'
            ' xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="EPUB/book.opf"'
            ' media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        archive_entry(archive, "EPUB/book.css", _CSS)

        def write_page(page: Page, root: Element) -> None:
            archive_entry(archive, f"EPUB/{page.name}", _xml(root))

        root, body = _xhtml(title, book.language)
        SubElement(body, "h1").text = file_text(book.title)
        if book.author:
            _paragraphs(body, [Paragraph(file_text(book.author), centered=True)])
        _paragraphs(body, book.front)
        write_page(front, root)
        for index, section in enumerate(book.sections, 1):
            page = Page(
                f"{section.kind}-{index:04}.xhtml", book.label(section.heading or "")
            )
            pages.append(page)
            root, body = _xhtml(page.label, book.language)
            if section.heading is not None:
                if section.level == 1:
                    entries.append(page)
                else:
                    entries[-1].children.append(page)
                SubElement(body, f"h{section.level}").text = file_text(section.heading)
            _paragraphs(body, section.body)
            write_page(page, root)
        archive_entry(
            archive, "EPUB/book.opf", _package(book, pages, title, identifier)
        )
        archive_entry(
            archive,
            "EPUB/nav.xhtml",
            _nav(entries, book.contents_heading, book.language),
        )
        archive_entry(
            archive, "EPUB/toc.ncx", _ncx(entries, title, identifier, book.language)
        )
    return buffer.getvalue()
