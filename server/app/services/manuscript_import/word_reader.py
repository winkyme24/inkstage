from dataclasses import dataclass, field
from difflib import SequenceMatcher
from xml.etree.ElementTree import Element

from app.core.errors import AppError
from app.services.manuscript_import.data import (
    MAX_FINDINGS,
    Block,
    Decoded,
    Finding,
    ManuscriptFinding,
    SourcePlace,
    characters,
)
from app.services.manuscript_import.word_archive import PARTS, open_word
from app.services.manuscript_import.word_numbering import (
    W,
    WordNumbers,
    WordStyles,
    attribute,
    symbol,
    value,
)

R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
ALTERNATE_TEXT = "{urn:inkstage:word-reader}alternate-text"
TEXT = {"t", "delText", "instrText", "delInstrText"}
NOTES: dict[str, ManuscriptFinding] = {
    "footnote": "footnote",
    "endnote": "endnote",
    "comment": "comment",
}


def tag_name(node: Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def own_text(node: Element) -> str:
    text = node.text or ""
    return text if text and (text.strip() or tag_name(node) in TEXT) else ""


def tail_text(node: Element) -> str:
    tail = node.tail or ""
    return tail if tail.strip() else ""


def _symbol_text(node: Element) -> str | None:
    raw = attribute(node, "char") or ""
    if (
        not raw
        or len(raw) > 4
        or any(letter not in "0123456789ABCDEFabcdef" for letter in raw)
    ):
        return None
    return symbol(attribute(node, "font"), int(raw, 16))


def extra_text(node: Element) -> list[str]:
    if node.tag == W + "noBreakHyphen":
        return ["‑"]
    if node.tag == W + "sym":
        return [_symbol_text(node) or "\ufffc"]
    if not node.attrib:
        return []
    tag = tag_name(node)
    if tag == "fldSimple":
        return [instruction] if (instruction := attribute(node, "instr")) else []
    if tag in {"docPr", "cNvPr", "shape", "imagedata"}:
        return [
            text
            for key, text in node.attrib.items()
            if text
            and key.rsplit("}", 1)[-1] in {"descr", "description", "alt", "title"}
        ]
    return []


def literal_text(element: Element) -> str:
    if not len(element):
        return own_text(element) + "".join(extra_text(element))
    pieces: list[str] = []

    def walk(node: Element) -> None:
        pieces.append(own_text(node))
        pieces.extend(extra_text(node))
        for child in node:
            walk(child)
            pieces.append(tail_text(child))

    walk(element)
    return "".join(pieces)


def _distinct_text(source: str, shown: str) -> str:
    """Return the characters of a supersequence that its displayed variant lacks."""
    index = 0
    extra: list[str] = []
    for char in source:
        if index < len(shown) and char == shown[index]:
            index += 1
        else:
            extra.append(char)
    return "".join(extra)


def _merge_alternatives(left: str, right: str) -> str:
    if left in right:
        return right
    if right in left:
        return left
    # Bound the alignment work for large or adversarial alternative branches.
    if len(left) * len(right) <= 1_000_000:
        pieces = []
        for op, a, b, c, d in SequenceMatcher(
            None, left, right, autojunk=False
        ).get_opcodes():
            pieces.append(left[a:b])
            if op != "equal":
                pieces.append(right[c:d])
        return "".join(pieces)
    prefix = 0
    while prefix < min(len(left), len(right)) and left[prefix] == right[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < min(len(left), len(right)) - prefix
        and left[-suffix - 1] == right[-suffix - 1]
    ):
        suffix += 1
    stop = len(right) - suffix
    return left[:prefix] + right[prefix:stop] + left[prefix:]


def _known_branch(branch: Element) -> bool:
    return any(
        element.tag.startswith(W)
        and (
            (tag_name(element) in TEXT and bool(element.text))
            or tag_name(element)
            in {"noBreakHyphen", "sym", "tab", "br", "cr", "fldSimple"}
        )
        for element in branch.iter()
    )


def _read_alternatives(node: Element) -> int:
    variants = [(branch, literal_text(branch)) for branch in node]
    # Count distinct text across all variants in document order before choosing
    # the representation to display. A missing discard finding then leaves a
    # visible difference in the independently counted source.
    source = ""
    for text in dict.fromkeys(text for _, text in variants):
        source = _merge_alternatives(source, text)
    preferred = next(
        (
            (branch, text)
            for branch, text in variants
            if branch.tag == MC + "Choice" and _known_branch(branch)
        ),
        None,
    )
    if preferred is None:
        preferred = next(
            (
                (branch, text)
                for branch, text in variants
                if branch.tag == MC + "Fallback"
            ),
            None,
        )
    tails = "".join(tail_text(branch) for branch, _ in variants)
    if preferred is None:
        node[:] = []
        omitted = source
    else:
        branch, shown = preferred
        node[:] = list(branch)
        omitted = own_text(branch) + _distinct_text(source, shown)
    if omitted or tails:
        finding = Element(ALTERNATE_TEXT)
        finding.text = omitted + tails
        node.append(finding)
    return characters(own_text(node)) + characters(source) + characters(tails)


def _count_source(node: Element) -> int:
    count = sum(map(characters, extra_text(node)))
    if text := own_text(node):
        count += characters(text)
    for child in node:
        count += _count_source(child)
        if tail := tail_text(child):
            count += characters(tail)
    if node.tag == MC + "AlternateContent":
        return _read_alternatives(node)
    return count


def note_text(note: Element) -> str:
    parts = [literal_text(child) for child in note]
    return own_text(note) + "\n".join(
        text + tail_text(child) for child, text in zip(note, parts, strict=True)
    )


@dataclass
class FieldState:
    place: SourcePlace
    visible: bool = False
    result: bool = False
    named: bool = False


@dataclass
class Paragraph:
    place: SourcePlace
    parts: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    attached: int = 0
    added: int = 0
    formatting: list[Element] = field(default_factory=list)

    def report(
        self,
        kind: ManuscriptFinding,
        *,
        text: str | None = None,
        detail: str | None = None,
        counted: int = 0,
    ) -> None:
        if len(self.findings) >= MAX_FINDINGS:
            raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
        self.findings.append(
            Finding(
                kind=kind,
                place=self.place,
                text=text,
                detail=detail,
                characters=counted,
            )
        )

    def omit(
        self, kind: ManuscriptFinding, text: str, detail: str | None = None
    ) -> None:
        self.report(kind, text=text or None, detail=detail, counted=characters(text))


class WordReader:
    def __init__(
        self,
        styles: WordStyles,
        numbers: WordNumbers,
        notes: dict[tuple[str, str], tuple[SourcePlace, str]],
    ) -> None:
        self.styles = styles
        self.numbers = numbers
        self.notes = notes
        self.fields: list[FieldState] = []
        self.blocks: list[Block] = []
        self.paragraph = 0
        self.join_next = False

    def _place(self) -> SourcePlace:
        self.paragraph += 1
        return SourcePlace(part=PARTS[0], paragraph=self.paragraph)

    def _words(self, paragraph: Paragraph, text: str) -> None:
        if self.fields and any(not field.visible for field in self.fields):
            paragraph.omit("field_instruction", text)
            self.fields[-1].named = True
            return
        if text:
            for field in self.fields:
                field.result = True
            paragraph.parts.append(text)

    def _instruction(self, paragraph: Paragraph, text: str) -> None:
        paragraph.report("field_instruction", counted=characters(text))
        if self.fields:
            self.fields[-1].named = True

    def _field_boundary(self, paragraph: Paragraph, node: Element) -> None:
        match attribute(node, "fldCharType"):
            case "begin":
                if len(self.fields) >= 96:
                    raise AppError("import.word_limits", 422)
                self.fields.append(FieldState(paragraph.place))
            case "separate" if self.fields:
                self.fields[-1].visible = True
            case "end" if self.fields:
                state = self.fields.pop()
                if not state.named:
                    paragraph.report("field_instruction")
                if not state.result:
                    paragraph.report("empty_field")

    def _note(self, paragraph: Paragraph, node: Element, name: str) -> None:
        kind = name.removesuffix("Reference")
        identifier = attribute(node, "id") or ""
        note = self.notes.pop((kind, identifier), None)
        text = note[1] if note is not None else ""
        paragraph.attached += characters(text)
        paragraph.omit(NOTES[kind], text, identifier or None)

    def _run(self, paragraph: Paragraph, node: Element) -> None:
        properties = node.find(W + "rPr")
        styles = self.styles.ancestry(value(properties, "rStyle"))
        formatting = [
            properties,
            *(style.find(W + "rPr") for style in styles),
            *paragraph.formatting,
        ]

        def enabled(name: str) -> bool:
            # Document-wide defaults are the baseline for emphasis. A default
            # hidden run, however, must still stay out of the body.
            parents = (
                [*formatting, self.styles.default_run]
                if name in {"vanish", "webHidden"}
                else formatting
            )
            for parent in parents:
                if parent is not None and (item := parent.find(W + name)) is not None:
                    setting = (attribute(item, "val") or "").casefold()
                    if name == "color" and setting in {"000000", "000"}:
                        return False
                    return setting not in {
                        "false",
                        "0",
                        "off",
                        "none",
                        "auto",
                    }
            return False

        if enabled("vanish") or enabled("webHidden"):
            paragraph.omit("hidden_text", literal_text(node))
        else:
            start = len(paragraph.parts)
            self._children(paragraph, node)
            if any(enabled(name) for name in ("b", "i", "u", "color")):
                words = "".join(paragraph.parts[start:])
                if words:
                    paragraph.report("emphasis", text=words[:80])

    def _object(self, paragraph: Paragraph, node: Element) -> None:
        ordinary: list[str] = []

        def collect(element: Element) -> None:
            if tag_name(element) in {"txbxContent", "textbox"}:
                paragraph.omit("text_box", literal_text(element))
                return
            ordinary.extend([own_text(element), *extra_text(element)])
            for child in element:
                collect(child)
                ordinary.append(tail_text(child))

        collect(node)
        paragraph.omit("object", "".join(ordinary), tag_name(node))

    def _children(self, paragraph: Paragraph, node: Element) -> None:
        if text := own_text(node):
            paragraph.omit("unknown_element", text, tag_name(node))
        for child in node:
            self.inline(paragraph, child)
            if text := tail_text(child):
                paragraph.omit("unknown_element", text, tag_name(node))

    def inline(self, paragraph: Paragraph, node: Element) -> None:
        tag = tag_name(node)
        if node.tag == MC + "AlternateContent":
            self._children(paragraph, node)
            return
        if node.tag == ALTERNATE_TEXT:
            paragraph.omit("alternate_content", literal_text(node))
            return
        if not node.tag.startswith(W):
            paragraph.omit("unknown_element", literal_text(node), tag)
            return
        match tag:
            case "p" | "sdt" | "sdtContent" | "smartTag":
                self._children(paragraph, node)
            case "r":
                self._run(paragraph, node)
            case "t":
                self._words(paragraph, literal_text(node))
            case "delText" | "delInstrText":
                paragraph.omit("deleted_text", literal_text(node), tag)
            case "ins" | "moveTo":
                paragraph.report("tracked_change", detail=tag)
                self._children(paragraph, node)
            case "del" | "moveFrom":
                paragraph.omit("deleted_text", literal_text(node), tag)
            case "footnoteReference" | "endnoteReference" | "commentReference":
                self._note(paragraph, node, tag)
            case "fldChar":
                self._field_boundary(paragraph, node)
                self._metadata(paragraph, node)
            case "instrText":
                self._instruction(paragraph, literal_text(node))
            case "fldSimple":
                self._instruction(paragraph, attribute(node, "instr") or "")
                start = len(paragraph.parts)
                self._children(paragraph, node)
                if len(paragraph.parts) == start:
                    paragraph.report("empty_field")
            case "hyperlink":
                paragraph.report(
                    "link",
                    detail=attribute(node, "anchor") or node.get(R + "id"),
                )
                self._children(paragraph, node)
            case "noBreakHyphen":
                self._words(paragraph, "‑")
            case "sym":
                glyph = _symbol_text(node)
                if glyph is not None:
                    self._words(paragraph, glyph)
                else:
                    font = (attribute(node, "font") or "?")[:100]
                    code = (attribute(node, "char") or "?")[:16]
                    paragraph.report(
                        "undefined_symbol", detail=f"{font}: {code}", counted=1
                    )
            case "br" | "cr":
                self._words(paragraph, "\n")
                paragraph.report("manual_break")
                self._metadata(paragraph, node)
            case "tab":
                start = len(paragraph.parts)
                self._words(paragraph, "\t")
                self._metadata(paragraph, node)
                # A tab element is a formatting instruction, not a source character.
                if len(paragraph.parts) > start:
                    paragraph.added += 1
            case "ruby":
                base = node.find(W + "rubyBase")
                for child in node:
                    if child is base:
                        self._children(paragraph, child)
                    elif tag_name(child) == "rt":
                        reading = literal_text(child)
                        paragraph.report(
                            "ruby",
                            text=reading,
                            detail=literal_text(base) if base is not None else None,
                            counted=characters(reading),
                        )
                    else:
                        self._metadata(paragraph, child)
                    if text := tail_text(child):
                        paragraph.omit("unknown_element", text, tag)
                if text := own_text(node):
                    paragraph.omit("unknown_element", text, tag)
            case "drawing" | "pict" | "object":
                self._object(paragraph, node)
            case "txbxContent":
                paragraph.omit("text_box", literal_text(node))
            case "tbl":
                self._table(paragraph, node)
            case (
                "pPr"
                | "rPr"
                | "sdtPr"
                | "sdtEndPr"
                | "sectPr"
                | "proofErr"
                | (
                    "bookmarkStart"
                    | "bookmarkEnd"
                    | "commentRangeStart"
                    | "commentRangeEnd"
                    | "moveFromRangeStart"
                    | "moveFromRangeEnd"
                    | "moveToRangeStart"
                    | "moveToRangeEnd"
                    | "lastRenderedPageBreak"
                )
            ):
                self._metadata(paragraph, node)
            case _:
                paragraph.omit("unknown_element", literal_text(node), tag)

    @staticmethod
    def _metadata(paragraph: Paragraph, node: Element) -> None:
        if text := literal_text(node):
            paragraph.omit("unknown_element", text, tag_name(node))

    @staticmethod
    def _table(paragraph: Paragraph, node: Element) -> None:
        # Separators are presentation only. Every cell and any unexpected text
        # elsewhere in the table is accounted for from the XML.
        cells: list[list[str]] = []

        def read_cells(element: Element, current: list[str] | None = None) -> None:
            if element.tag == W + "tc":
                current = []
                cells.append(current)
            if current is not None:
                current.extend([own_text(element), *extra_text(element)])
            for child in element:
                read_cells(child, current)
                if current is not None:
                    current.append(tail_text(child))

        read_cells(node)
        text = literal_text(node)
        paragraph.report(
            "table",
            detail="\n".join("".join(cell) for cell in cells),
            text=text,
            counted=characters(text),
        )

    def _paragraph(self, node: Element) -> None:
        paragraph = Paragraph(self._place())
        style, contents, number_id, index, paragraph.formatting = self.styles.paragraph(
            node.find(W + "pPr")
        )
        if number_id is not None:
            prefix = self.numbers.take(number_id, index)
            if prefix is None:
                paragraph.report("undefined_number", detail=number_id)
            elif prefix:
                paragraph.parts.append(prefix)
                paragraph.added += characters(prefix)
                paragraph.report("added_number", text=prefix)
        self._children(paragraph, node)
        if contents:
            paragraph.report("contents")
        removed_mark = node.find(f"{W}pPr/{W}rPr/{W}del") is not None
        if removed_mark:
            paragraph.report("tracked_change", detail="deleted_paragraph_mark")
        block = Block(
            "".join(paragraph.parts),
            paragraph.place,
            characters(literal_text(node)) + paragraph.attached,
            paragraph.added,
            style,
            contents,
            paragraph.findings,
        )
        if self.join_next and self.blocks and self.blocks[-1].structural:
            previous = self.blocks[-1]
            previous.text += block.text
            previous.source += block.source
            previous.added += block.added
            previous.findings.extend(block.findings)
        else:
            if removed_mark and not block.text:
                block.structural = False
            self.blocks.append(block)
        self.join_next = removed_mark

    def _outside(self, paragraph: Paragraph) -> None:
        if paragraph.findings:
            self.blocks.append(
                Block(
                    "",
                    paragraph.place,
                    sum(item.characters for item in paragraph.findings),
                    findings=paragraph.findings,
                    structural=False,
                )
            )

    def body(self, node: Element) -> None:
        if text := own_text(node):
            paragraph = Paragraph(self._place())
            paragraph.omit("unknown_element", text, tag_name(node))
            self._outside(paragraph)
        for child in node:
            if child.tag == W + "p":
                self._paragraph(child)
            elif child.tag in {W + "sdt", W + "sdtContent", MC + "AlternateContent"}:
                self.body(child)
            else:
                paragraph = Paragraph(self._place())
                self.inline(paragraph, child)
                if paragraph.parts:
                    self.blocks.append(
                        Block(
                            "".join(paragraph.parts),
                            paragraph.place,
                            characters(literal_text(child)) + paragraph.attached,
                            paragraph.added,
                            findings=paragraph.findings,
                        )
                    )
                else:
                    self._outside(paragraph)
            if text := tail_text(child):
                paragraph = Paragraph(self._place())
                paragraph.omit("unknown_element", text, tag_name(node))
                self._outside(paragraph)


def read_word(data: bytes) -> Decoded:
    archive = open_word(data)
    document = archive.read(PARTS[0])
    if (
        document is None
        or document.tag != W + "document"
        or (body := document.find(W + "body")) is None
    ):
        raise AppError("import.word_invalid", 422)
    styles, numbers = archive.read(PARTS[1]), archive.read(PARTS[2])

    source = _count_source(document)
    findings: list[Finding] = []
    notes = {}
    for part, node in zip(PARTS[1:3], (styles, numbers), strict=True):
        if node is not None:
            source += _count_source(node)
        if node is not None and (text := literal_text(node)):
            findings.append(
                Finding(
                    kind="unknown_element",
                    place=SourcePlace(part=part),
                    text=text,
                    detail=tag_name(node),
                    characters=characters(text),
                )
            )
    for kind, part in zip(NOTES, PARTS[3:], strict=True):
        if (root := archive.read(part)) is None:
            continue
        source += _count_source(root)
        other = [own_text(root)]
        for index, child in enumerate(root, 1):
            identifier = attribute(child, "id")
            if (
                child.tag == W + kind
                and identifier is not None
                and (kind, identifier) not in notes
            ):
                notes[kind, identifier] = (
                    SourcePlace(part=part, paragraph=index),
                    note_text(child),
                )
            else:
                other.append(literal_text(child))
            other.append(tail_text(child))
        if text := "".join(other):
            findings.append(
                Finding(
                    kind="unknown_element",
                    place=SourcePlace(part=part),
                    text=text,
                    detail=tag_name(root),
                    characters=characters(text),
                )
            )
    outside_body = own_text(document) + "".join(
        (literal_text(child) if child is not body else "") + tail_text(child)
        for child in document
    )
    if outside_body:
        findings.append(
            Finding(
                kind="unknown_element",
                place=SourcePlace(part=PARTS[0]),
                text=outside_body,
                detail="document",
                characters=characters(outside_body),
            )
        )
    reader = WordReader(WordStyles(styles), WordNumbers(numbers), notes)
    reader.body(body)
    if not (findings or reader.fields or reader.notes) and all(
        not (block.text or block.findings or block.source) for block in reader.blocks
    ):
        raise AppError("import.empty_manuscript", 422)
    for state in reader.fields:
        findings.append(Finding(kind="empty_field", place=state.place))
    for (kind, identifier), (place, text) in reader.notes.items():
        findings.append(
            Finding(
                kind=NOTES[kind],
                place=place,
                text=text or None,
                detail=identifier,
                characters=characters(text),
            )
        )
    for part in sorted(archive.names):
        if part.startswith(("word/header", "word/footer")) and part.endswith(".xml"):
            findings.append(Finding(kind="header_footer", place=SourcePlace(part=part)))
        elif part.startswith(("word/media/", "word/embeddings/")) and not part.endswith(
            "/"
        ):
            findings.append(Finding(kind="object", place=SourcePlace(part=part)))
        elif part == "word/vbaProject.bin":
            findings.append(
                Finding(kind="object", place=SourcePlace(part=part), detail="macro")
            )
    if (
        len(findings) + sum(len(block.findings) for block in reader.blocks)
        > MAX_FINDINGS
    ):
        raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
    return Decoded("word", None, reader.blocks, source, findings)
