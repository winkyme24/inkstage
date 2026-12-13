import re
from dataclasses import dataclass
from email import policy
from email.message import Message
from email.parser import BytesHeaderParser
from typing import Any, cast

from pydantic import TypeAdapter, ValidationError

from app.core.errors import AppError
from app.services.entity_data import entity_validation_error
from app.services.manuscript_import.reader_data import (
    MAX_UPLOAD,
    ImportChoices,
    ManuscriptEncoding,
)

MAX_METADATA = 1024 * 1024
MAX_REQUEST = MAX_UPLOAD + MAX_METADATA
MAX_HEADER = 8192
FIELDS = frozenset({"file", "encoding", "choices", "token", "accepted_difference"})
ENCODING = TypeAdapter[ManuscriptEncoding](cast(Any, ManuscriptEncoding))


@dataclass(frozen=True)
class Upload:
    file: bytes
    filename: str
    encoding: ManuscriptEncoding | None
    choices: ImportChoices
    token: str | None
    accepted_difference: int | None


def _invalid() -> AppError:
    return AppError("import.upload_invalid", 422)


def _boundary(content_type: str) -> bytes:
    header = Message()
    header["Content-Type"] = content_type
    value = header.get_param("boundary")
    if header.get_content_type() != "multipart/form-data" or not isinstance(value, str):
        raise _invalid()
    if not re.fullmatch(r"[!-~]{1,70}", value):
        raise _invalid()
    return b"--" + value.encode("ascii")


def _next_boundary(payload: bytearray, marker: bytes, start: int) -> int:
    while (position := payload.find(marker, start)) != -1:
        suffix = position + len(marker)
        ending = payload[suffix : suffix + 2]
        if ending == b"\r\n" or (
            ending == b"--"
            and len(payload) - suffix <= 4
            and bytes(payload[suffix:]) in (b"--", b"--\r\n")
        ):
            return position
        start = suffix
    raise _invalid()


def parse_upload(payload: bytearray, content_type: str) -> Upload:
    boundary = _boundary(content_type)
    if not payload.startswith(boundary + b"\r\n"):
        raise _invalid()
    marker = b"\r\n" + boundary
    position = len(boundary) + 2
    fields: dict[str, bytes] = {}
    filename: str | None = None
    while True:
        end_headers = payload.find(b"\r\n\r\n", position, position + MAX_HEADER)
        if end_headers == -1:
            raise _invalid()
        headers = BytesHeaderParser(policy=policy.default).parsebytes(
            bytes(payload[position:end_headers])
        )
        if (
            headers.defects
            or len(headers.get_all("Content-Disposition", [])) != 1
            or headers.get_content_disposition() != "form-data"
            or headers.get("Content-Transfer-Encoding") is not None
        ):
            raise _invalid()
        field = headers.get_param("name", header="Content-Disposition")
        if not isinstance(field, str) or field not in FIELDS or field in fields:
            raise _invalid()
        if field == "file":
            filename = headers.get_filename()
            if not filename:
                raise _invalid()
        elif headers.get_filename() is not None:
            raise _invalid()
        start = end_headers + 4
        end = _next_boundary(payload, marker, start)
        if end - start > (MAX_UPLOAD if field == "file" else MAX_METADATA):
            raise AppError("import.manuscript_too_large", 413)
        fields[field] = bytes(memoryview(payload)[start:end])
        position = end + len(marker)
        if payload[position : position + 2] == b"--":
            break
        position += 2
    if filename is None or "file" not in fields:
        raise _invalid()
    try:
        encoding = (
            ENCODING.validate_python(fields["encoding"].decode("ascii"))
            if "encoding" in fields
            else None
        )
        choices = ImportChoices.model_validate_json(fields.get("choices", b"{}"))
        token = fields["token"].decode("ascii") if "token" in fields else None
        difference = fields.get("accepted_difference")
        if difference is not None and not re.fullmatch(rb"-?[0-9]{1,9}", difference):
            raise _invalid()
    except UnicodeError:
        raise _invalid() from None
    except ValidationError as exc:
        raise entity_validation_error(exc, "body") from None
    return Upload(
        fields["file"],
        filename,
        encoding,
        choices,
        token,
        int(difference) if difference is not None else None,
    )
