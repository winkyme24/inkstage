import codecs
import re
from dataclasses import replace
from pathlib import PurePath

from app.core.app_error import AppError
from app.services.manuscript_import.chapters import plan_chapters
from app.services.manuscript_import.reader_data import (
    MAX_FINDINGS,
    MAX_LINES,
    MAX_UPLOAD,
    Block,
    Decoded,
    Finding,
    ImportChoices,
    ManuscriptEncoding,
    ManuscriptKind,
    ReaderPlan,
    SourcePlace,
    characters,
)
from app.services.manuscript_import.word_reader import read_word

CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ufffe\uffff]")
COMPOUND = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _big5_character(error: UnicodeError) -> tuple[str, int]:
    if not isinstance(error, UnicodeDecodeError):
        raise error
    start = error.start
    lead, *trail = error.object[start : start + 2]
    width = 1
    if (
        0x81 <= lead <= 0xFE
        and trail
        and (0x40 <= trail[0] <= 0x7E or 0xA1 <= trail[0] <= 0xFE)
    ):
        width = 2
        try:
            return error.object[start : start + width].decode(
                "big5hkscs"
            ), start + width
        except UnicodeDecodeError:
            pass
    code = int.from_bytes(error.object[start : start + width], "big")
    return chr(0xD800 + (code >> 8)) + chr(0xDC00 + (code & 255)), start + width


def _gb_character(error: UnicodeError) -> tuple[str, int]:
    if isinstance(error, UnicodeDecodeError) and error.object[error.start] == 0x80:
        return "\udc80", error.start + 1
    raise error


codecs.register_error("inkstage_big5", _big5_character)
codecs.register_error("inkstage_gb18030", _gb_character)
LEGACY_MARK = re.compile(r"[\ud800-\ud8ff][\udc00-\udcff]|\udc80")


def decode_text(
    data: bytes,
    explicit: ManuscriptEncoding | None,
) -> tuple[str, ManuscriptEncoding]:
    if explicit is None:
        if data.startswith(codecs.BOM_UTF16_LE):
            return _decode(data, "utf-16-le"), "utf-16"
        if data.startswith(codecs.BOM_UTF16_BE):
            return _decode(data, "utf-16-be"), "utf-16"
        try:
            return data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            explicit = "gb18030"
    if explicit == "utf-16":
        endian = "utf-16-be" if data.startswith(codecs.BOM_UTF16_BE) else "utf-16-le"
        return _decode(data, endian), explicit
    if explicit == "big5":
        return data.decode("cp950", errors="inkstage_big5"), explicit
    if explicit == "gb18030":
        try:
            return data.decode("gb18030", errors="inkstage_gb18030"), explicit
        except UnicodeDecodeError:
            raise AppError("import.encoding_invalid", 422) from None
    return _decode(data, explicit), explicit


def _legacy_line(block: Block, initial_offset: int) -> None:
    offset = initial_offset

    def replace(match: re.Match[str]) -> str:
        nonlocal offset
        if len(block.findings) >= MAX_FINDINGS:
            raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
        place = block.place.model_copy(update={"column": match.start() + 1 + offset})
        raw = match[0]
        if raw == "\udc80":
            block.findings.append(
                Finding(kind="encoding_replacement", place=place, detail="80 → U+20AC")
            )
            return "€"
        code = (ord(raw[0]) - 0xD800) * 256 + ord(raw[1]) - 0xDC00
        offset -= 1
        block.source -= 1
        block.findings.append(
            Finding(
                kind="encoding_unreadable",
                place=place,
                detail=f"{code:02X}",
                characters=1,
            )
        )
        return ""

    block.text = LEGACY_MARK.sub(replace, block.text)


def _decode(data: bytes, encoding: str) -> str:
    try:
        return data.decode(encoding, errors="strict")
    except UnicodeError:
        raise AppError("import.encoding_invalid", 422) from None


def clean(block: Block) -> Block:
    block.text = block.text.replace("\r\n", "\n").replace("\r", "\n")
    if not CONTROL.search(block.text):
        return block

    def remove(match: re.Match[str]) -> str:
        if len(block.findings) >= MAX_FINDINGS:
            raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
        character = match[0]
        makes_break = character in "\v\f"
        block.findings.append(
            Finding(
                kind="control_break" if makes_break else "control_removed",
                place=block.place,
                detail=f"U+{ord(character):04X}",
                characters=1,
            )
        )
        return "\n" if makes_break else ""

    block.text = CONTROL.sub(remove, block.text)
    return block


def manuscript_kind(data: bytes, filename: str) -> ManuscriptKind:
    if not data:
        raise AppError("import.empty_manuscript", 422)
    if len(data) > MAX_UPLOAD:
        raise AppError("import.manuscript_too_large", 413)
    extension = PurePath(filename).suffix.lower()
    if data.startswith(COMPOUND):
        if extension == ".docx" or "EncryptedPackage".encode("utf-16-le") in data:
            raise AppError("import.protected", 422)
        raise AppError("import.legacy_word", 422)
    if data.startswith(b"\xffWPC") or extension in {".doc", ".wps", ".docm"}:
        raise AppError("import.legacy_word", 422)
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")) or extension == ".docx":
        return "word"
    if extension not in {".txt", ".md", ".markdown"}:
        raise AppError("import.unsupported_manuscript", 422)
    return "markdown" if extension != ".txt" else "text"


def read_manuscript(
    data: bytes, filename: str, encoding: ManuscriptEncoding | None
) -> Decoded:
    kind = manuscript_kind(data, filename)
    if kind == "word":
        decoded = read_word(data)
        decoded.blocks = [clean(block) for block in decoded.blocks]
        return decoded
    value, chosen = decode_text(data, encoding)
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.removeprefix("\ufeff").strip():
        raise AppError("import.empty_manuscript", 422)
    line_count = normalized.count("\n") + 1
    if line_count > MAX_LINES:
        raise AppError(
            "import.line_limit", 422, {"count": line_count, "limit": MAX_LINES}
        )
    blocks: list[Block] = []
    findings = 0
    for index, line in enumerate(normalized.split("\n"), 1):
        block = Block(line, SourcePlace(part="text", line=index), len(line))
        has_mark = index == 1 and line.startswith("\ufeff")
        if has_mark:
            block.text = line[1:]
            block.findings.append(
                Finding(
                    kind="encoding_mark",
                    place=block.place.model_copy(update={"column": 1}),
                    detail="U+FEFF",
                    characters=1,
                )
            )
        _legacy_line(block, int(has_mark))
        clean(block)
        findings += len(block.findings)
        if findings > MAX_FINDINGS:
            raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
        blocks.append(block)
    return Decoded(
        kind,
        chosen,
        blocks,
        sum(block.source for block in blocks),
    )


def read_plan(
    data: bytes,
    filename: str,
    encoding: ManuscriptEncoding | None,
    choices: ImportChoices,
    *,
    confirming: bool,
) -> ReaderPlan:
    decoded = read_manuscript(data, filename, encoding)
    visible = [block.text for block in decoded.blocks if block.structural]
    sample = [_sample(visible, 0), _sample(visible, sum(map(len, visible)) // 2)]
    entries, report, chapters, front = plan_chapters(decoded, choices)
    if len(front) > 20 or any(len(entry) > 30_000 for entry in front):
        raise AppError("import.front_matter_limit", 422)
    if any(
        len(heading) > 500
        for chapter in chapters
        for heading in (chapter.heading, chapter.volume_heading)
        if heading is not None
    ):
        raise AppError("import.heading_limit", 422)
    return ReaderPlan(
        decoded.kind,
        decoded.encoding,
        sample,
        entries,
        report,
        [
            replace(chapter, text=chapter.text if confirming else "", source_blocks=())
            for chapter in chapters
        ],
        [characters(chapter.text) for chapter in chapters],
        front,
        decoded.heading_candidates,
    )


def _sample(blocks: list[str], offset: int) -> str:
    remaining = 360
    result: list[str] = []
    for block in blocks:
        if offset > len(block):
            offset -= len(block) + 1
            continue
        excerpt = block[offset : offset + remaining]
        result.append(excerpt)
        remaining -= len(excerpt) + 1
        offset = 0
        if remaining <= 0 or len(result) == 4:
            break
    return "\n".join(result)
