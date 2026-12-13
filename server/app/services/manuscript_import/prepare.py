import hashlib
import hmac
import json
import logging
from uuid import UUID

from app.core.errors import AppError
from app.services.manuscript_import.chapters import plan_chapters
from app.services.manuscript_import.data import ManuscriptPreview, Prepared
from app.services.manuscript_import.reader import read_manuscript
from app.services.manuscript_import.upload import Upload, parse_upload

logger = logging.getLogger(__name__)


def prepare(
    payload: bytearray,
    content_type: str,
    key: bytes,
    owner: UUID,
    project: UUID,
    *,
    confirming: bool = False,
) -> tuple[Prepared, Upload]:
    upload = parse_upload(payload, content_type)
    decoded = read_manuscript(upload.file, upload.filename, upload.encoding)
    entries, report, chapters, front = plan_chapters(decoded, upload.choices)
    checksum = hashlib.sha256(upload.file).hexdigest()
    claims = json.dumps(
        {
            "version": 1,
            "file": checksum,
            "owner": owner.hex,
            "project": project.hex,
            "kind": decoded.kind,
            "encoding": decoded.encoding,
            "requested_encoding": upload.encoding,
            "choices": upload.choices.model_dump(mode="json"),
            "difference": report.figures.difference,
            "discrepancies": [
                (entry.id, entry.figures.difference)
                for entry in entries
                if entry.figures.difference
            ],
            "outside_entries": report.difference_outside_entries,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    token = hmac.digest(key, claims, "sha256").hex()
    mismatch = bool(
        report.figures.difference
        or report.entries_with_difference
        or report.difference_outside_entries
    )
    if mismatch:
        logger.warning(
            "Manuscript reader difference kind=%s difference=%d entries=%d",
            decoded.kind,
            report.figures.difference,
            len(report.entries_with_difference),
        )
    if confirming:
        if upload.token is None or not hmac.compare_digest(upload.token, token):
            raise AppError("import.preview_changed", 409)
        if (mismatch or upload.accepted_difference is not None) and (
            upload.accepted_difference != report.figures.difference
        ):
            raise AppError(
                "import.difference_unaccepted",
                422,
                {"difference": report.figures.difference},
            )
        if not chapters and not front:
            raise AppError("import.no_selection", 422)
    visible = [block.text for block in decoded.blocks if block.structural]
    # Choose the middle by character offset so huge unbroken paragraphs also
    # supply a useful sample. Slice the stored blocks without joining the book.
    sample = [_sample(visible, 0), _sample(visible, sum(map(len, visible)) // 2)]
    preview = ManuscriptPreview(
        kind=decoded.kind,
        encoding=decoded.encoding,
        sample=sample,
        file_hash=checksum,
        token=token,
        entries=entries,
        report=report,
        choices=upload.choices,
    )
    return Prepared(preview, chapters, front), upload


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
