"""Framed DOCX decoding for the isolated reader process."""

import gc
import struct
import sys
from dataclasses import dataclass
from typing import BinaryIO

from pydantic import RootModel, TypeAdapter

from app.core.app_error import AppError
from app.core.schema import StrictFields
from app.services.manuscript_import.reader import read_plan
from app.services.manuscript_import.reader_data import (
    MAX_UPLOAD,
    ImportChoices,
    ReaderPlan,
)

FRAME = struct.Struct("!I")
MAX_OPTIONS = 2 * 1024 * 1024
# Allow for expanded Word XML, JSON escaping, and paragraph and finding metadata.
MAX_REPLY = 192 * 1024 * 1024


@dataclass
class WordError:
    code: str
    status: int
    params: dict[str, object]
    message_suffixes: tuple[str, ...] = ()


class WordOptions(StrictFields):
    choices: ImportChoices
    confirming: bool


class WordReply(RootModel[ReaderPlan | WordError]):
    pass


WIRE_REPLY = TypeAdapter(WordReply)


def read_frame(source: BinaryIO, limit: int) -> bytes | None:
    header = source.read(FRAME.size)
    if len(header) != FRAME.size:
        return None
    (size,) = FRAME.unpack(header)
    if not 0 < size <= limit:
        return None
    data = source.read(size)
    return data if len(data) == size else None


def exchange(source: BinaryIO, destination: BinaryIO) -> bool:
    raw_options = read_frame(source, MAX_OPTIONS)
    if raw_options is None:
        return False
    options = WordOptions.model_validate_json(raw_options)
    data = read_frame(source, MAX_UPLOAD)
    if data is None:
        return False
    result: ReaderPlan | WordError
    try:
        result = read_plan(
            data, "upload.docx", None, options.choices, confirming=options.confirming
        )
    except AppError as error:
        result = WordError(
            error.code, error.status, error.params, error.message_suffixes
        )
    payload = WIRE_REPLY.dump_json(WordReply(result), exclude_defaults=True)
    if len(payload) > MAX_REPLY:
        result = WordError("import.word_limits", 422, {})
        payload = WordReply(result).model_dump_json().encode()
    destination.write(FRAME.pack(len(payload)))
    destination.write(payload)
    destination.flush()
    return isinstance(result, ReaderPlan)


def main() -> None:
    while exchange(sys.stdin.buffer, sys.stdout.buffer):
        # Expat's handlers can form cycles containing the document tree.
        gc.collect()


if __name__ == "__main__":
    main()
