import logging
import struct
from collections.abc import Iterable, Iterator
from functools import cache, lru_cache
from io import BytesIO
from threading import Lock
from typing import NoReturn
from xml.etree.ElementTree import Element, TreeBuilder
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile, ZipInfo
from zlib import crc32, decompressobj
from zlib import error as ZlibError

from app.core.app_error import AppError

PARTS = (
    "word/document.xml",
    "word/styles.xml",
    "word/numbering.xml",
    "word/footnotes.xml",
    "word/endnotes.xml",
    "word/comments.xml",
)
MAX_PARTS = 2048
MAX_CENTRAL_DIRECTORY = 2 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
# 750,000 characters split into short paragraphs with several formatted runs
# can exceed 400,000 XML elements even when well under the byte limit.
MAX_ELEMENTS = 1_200_000
MAX_DEPTH = 96
CHUNK = 32 * 1024
LOCAL_HEADER = struct.Struct("<IHHHHHIIIHH")
DIRECTORY_END = struct.Struct("<IHHHHIIH")
logger = logging.getLogger(__name__)
_reader_lock = Lock()


def _invalid() -> AppError:
    return AppError("import.word_invalid", 422)


def _reject_xml(*_: object) -> NoReturn:
    raise _invalid()


class ElementBudget:
    def __init__(self) -> None:
        self.remaining = MAX_ELEMENTS

    def take(self) -> None:
        self.remaining -= 1
        if self.remaining < 0:
            raise AppError("import.word_complexity", 422, {"limit": MAX_ELEMENTS})


def parse_xml(chunks: Iterable[bytes], budget: ElementBudget | None = None) -> Element:
    builder = TreeBuilder()
    reader = expat.ParserCreate(namespace_separator="}")
    reader.StartDoctypeDeclHandler = _reject_xml
    reader.ExternalEntityRefHandler = _reject_xml
    depth = 0
    budget = budget if budget is not None else ElementBudget()

    @lru_cache(maxsize=256)
    def name(value: str) -> str:
        return "{" + value if "}" in value else value

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise AppError("import.word_depth", 422, {"limit": MAX_DEPTH})
        budget.take()
        builder.start(
            name(tag), {name(key): value for key, value in attributes.items()}
        )

    def end(tag: str) -> None:
        nonlocal depth
        depth -= 1
        builder.end(name(tag))

    reader.StartElementHandler = start
    reader.EndElementHandler = end
    reader.CharacterDataHandler = builder.data
    try:
        for chunk in chunks:
            reader.Parse(chunk, False)
        reader.Parse(b"", True)
        return builder.close()
    except (expat.ExpatError, ValueError):
        raise _invalid() from None


SELF_TEST_DOCUMENTS = (
    b'<!DOCTYPE a [<!ENTITY b "sample"><!ENTITY c "&b;&b;">]><a>&c;</a>',
    b'<!DOCTYPE a [<!ENTITY b SYSTEM "urn:inkstage:self-test">]><a>&b;</a>',
    b"<!DOCTYPE a><a/>",
)


@cache
def reader_safe() -> bool:
    safe = expat.version_info >= (2, 4, 0)
    if safe:
        for document in SELF_TEST_DOCUMENTS:
            try:
                parse_xml((document,))
            except AppError as exc:
                if exc.code == "import.word_invalid":
                    continue
            except Exception:
                pass
            safe = False
            break
    if not safe:
        logger.error("Word reader disabled because its XML self-test failed")
    return safe


def _check_directory(data: bytes) -> None:
    # Bound the work ZipFile does before it has a list of entries.
    offset = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if offset < 0 or len(data) - offset < DIRECTORY_END.size:
        raise _invalid()
    _, disk, directory_disk, on_disk, count, size, _, comment = (
        DIRECTORY_END.unpack_from(data, offset)
    )
    if (
        disk
        or directory_disk
        or on_disk != count
        or offset + DIRECTORY_END.size + comment != len(data)
    ):
        raise _invalid()
    if count > MAX_PARTS or size > MAX_CENTRAL_DIRECTORY:
        raise AppError("import.word_limits", 422)


class WordArchive:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.expanded = 0
        self.elements = ElementBudget()
        self.parts: dict[str, ZipInfo] = {}
        _check_directory(data)
        try:
            with ZipFile(BytesIO(data)) as archive:
                entries = archive.infolist()
                self.directory_offset = archive.start_dir
        except (BadZipFile, UnicodeError, ValueError, NotImplementedError):
            raise _invalid() from None
        if len(entries) > MAX_PARTS:
            raise AppError("import.word_limits", 422)
        self.names = {entry.filename for entry in entries}
        if "[Content_Types].xml" not in self.names or PARTS[0] not in self.names:
            raise _invalid()
        for part in entries:
            if part.filename in PARTS:
                if part.filename in self.parts:
                    raise _invalid()
                if part.flag_bits & 1:
                    raise AppError("import.protected", 422)
                self.parts[part.filename] = part

    def _compressed(self, part: ZipInfo) -> Iterator[bytes]:
        offset = part.header_offset
        if not 0 <= offset <= self.directory_offset - LOCAL_HEADER.size:
            raise _invalid()
        magic, _, flags, method, _, _, _, _, _, size, extra = LOCAL_HEADER.unpack_from(
            self.data, offset
        )
        start = offset + LOCAL_HEADER.size
        end = start + size + extra
        finish = end + part.compress_size
        if flags & 1:
            raise AppError("import.protected", 422)
        if (
            magic != 0x04034B50
            or flags != part.flag_bits
            or method != part.compress_type
            or not end <= finish <= self.directory_offset
            or self.data[start : start + size] != part.filename.encode("ascii")
        ):
            raise _invalid()
        for index in range(end, finish, CHUNK):
            yield self.data[index : min(index + CHUNK, finish)]

    def _decoded(self, part: ZipInfo) -> Iterator[bytes]:
        compressed = self._compressed(part)
        if part.compress_type == 0:
            yield from compressed
            return
        if part.compress_type != 8:
            raise _invalid()
        inflater = decompressobj(-15)
        try:
            for block in compressed:
                while block:
                    decoded = inflater.decompress(block, CHUNK)
                    if inflater.unused_data:
                        raise _invalid()
                    if decoded:
                        yield decoded
                    block = inflater.unconsumed_tail
            if not inflater.eof:
                raise _invalid()
        except ZlibError:
            raise _invalid() from None

    def _read(self, part: ZipInfo) -> Iterator[bytes]:
        # Count every byte emitted by the decompressor, even after a false
        # uncompressed size advertised in the archive's directory.
        size = checksum = 0
        for block in self._decoded(part):
            size += len(block)
            self.expanded += len(block)
            if self.expanded > MAX_EXPANDED:
                raise AppError("import.word_limits", 422)
            checksum = crc32(block, checksum)
            yield block
        if size != part.file_size or checksum != part.CRC:
            raise _invalid()

    def read(self, name: str) -> Element | None:
        part = self.parts.get(name)
        return parse_xml(self._read(part), self.elements) if part is not None else None


def open_word(data: bytes) -> WordArchive:
    with _reader_lock:
        if not reader_safe():
            raise AppError("import.reader_unsafe", 422)
    return WordArchive(data)
