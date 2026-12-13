import codecs
import re
from pathlib import PurePath

from app.core.errors import AppError
from app.services.manuscript_import.data import (
    MAX_FINDINGS,
    MAX_LINES,
    MAX_UPLOAD,
    Block,
    Decoded,
    Finding,
    ManuscriptEncoding,
    SourcePlace,
    characters,
)
from app.services.manuscript_import.word_reader import read_word

CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ufffe\uffff]")
COMPOUND = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def decode_text(
    data: bytes,
    explicit: ManuscriptEncoding | None,
) -> tuple[str, ManuscriptEncoding]:
    if explicit is None:
        if data.startswith(codecs.BOM_UTF8):
            return _decode(data[len(codecs.BOM_UTF8) :], "utf-8"), "utf-8"
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return _decode(data, "utf-16"), "utf-16"
        try:
            return data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            return _decode(data, "gb18030"), "gb18030"
    if explicit == "utf-8":
        data = data.removeprefix(codecs.BOM_UTF8)
    if explicit in {"utf-16", "utf-16-le", "utf-16-be"}:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return _decode(
                data, "utf-16" if explicit == "utf-16" else explicit
            ).removeprefix("\ufeff"), explicit
        if explicit == "utf-16":
            return _decode(data, "utf-16-le"), explicit
    return _decode(data, explicit), explicit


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


def read_manuscript(
    data: bytes,
    filename: str,
    encoding: ManuscriptEncoding | None,
) -> Decoded:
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
        decoded = read_word(data)
        decoded.blocks = [clean(block) for block in decoded.blocks]
        return decoded
    if extension not in {".txt", ".md", ".markdown"}:
        raise AppError("import.unsupported_manuscript", 422)
    value, chosen = decode_text(data, encoding)
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    line_count = normalized.count("\n") + 1
    if line_count > MAX_LINES:
        raise AppError(
            "import.line_limit", 422, {"count": line_count, "limit": MAX_LINES}
        )
    blocks: list[Block] = []
    findings = 0
    for index, line in enumerate(normalized.split("\n"), 1):
        block = clean(Block(line, SourcePlace(part="text", line=index), len(line)))
        findings += len(block.findings)
        if findings > MAX_FINDINGS:
            raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
        blocks.append(block)
    return Decoded(
        "markdown" if extension in {".md", ".markdown"} else "text",
        chosen,
        blocks,
        characters(value),
    )
