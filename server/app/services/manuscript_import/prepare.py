import hashlib
import hmac
import json
import logging
from collections import Counter
from collections.abc import Callable
from uuid import NAMESPACE_OID, UUID, uuid5

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.services.manuscript_import.chapters import plan_chapters
from app.services.manuscript_import.data import (
    ImportReport,
    ManuscriptEntryKind,
    ManuscriptPreview,
    PlannedFrontMatter,
    PlannedScene,
    Prepared,
    characters,
)
from app.services.manuscript_import.reader import read_manuscript
from app.services.manuscript_import.upload import Upload, parse_upload
from app.services.output_data import LayoutMark
from app.services.scene_data import VersionText, hash_text

logger = logging.getLogger(__name__)


def prepare(
    payload: bytearray,
    content_type: str,
    key: bytes,
    owner: UUID,
    project: UUID,
    *,
    fallback_title: Callable[[ManuscriptEntryKind, int], str] | None = None,
    confirming: bool = False,
) -> tuple[Prepared, Upload]:
    upload = parse_upload(payload, content_type)
    decoded = read_manuscript(upload.file, upload.filename, upload.encoding)
    visible = [block.text for block in decoded.blocks if block.structural]
    # Excerpt the decoded text before heading and layout choices change it.
    sample = [_sample(visible, 0), _sample(visible, sum(map(len, visible)) // 2)]
    entries, report, chapters, front = plan_chapters(decoded, upload.choices)
    if len(front) > 20 or any(len(entry) > 30_000 for entry in front):
        raise AppError("import.front_matter_limit", 422)
    checksum = hashlib.sha256(upload.file).hexdigest()
    choices = upload.choices.model_dump(mode="json")
    if not upload.choices.headings:
        choices.pop("headings")
    if upload.choices.doubtful_headings == "auto":
        choices.pop("doubtful_headings")
    claims = json.dumps(
        {
            "version": 1,
            "file": checksum,
            "owner": owner.hex,
            "project": project.hex,
            "kind": decoded.kind,
            "encoding": decoded.encoding,
            "requested_encoding": upload.encoding,
            "choices": choices,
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
    matching_token = upload.token is not None and hmac.compare_digest(
        upload.token, token
    )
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
    parts = Counter(chapter.entry_id for chapter in chapters)
    seen: Counter[int] = Counter()
    scenes: list[PlannedScene] = []
    for position, chapter in enumerate(chapters, 1):
        seen[chapter.entry_id] += 1
        title = chapter.title
        if title is None:
            title = (
                fallback_title(chapter.kind, position)
                if fallback_title
                else str(position)
            )
        scenes.append(
            PlannedScene(
                entry_id=chapter.entry_id,
                title=title,
                part=seen[chapter.entry_id],
                parts=parts[chapter.entry_id],
                position=position,
                place=chapter.place,
                characters=characters(chapter.text),
            )
        )
    front_ids = {
        entry.id
        for entry in upload.choices.entries
        if entry.placement == "front_matter"
    }
    preview = ManuscriptPreview(
        import_id=uuid5(NAMESPACE_OID, token),
        scenes=scenes,
        front_matter=[
            PlannedFrontMatter(entry_id=entry.id, characters=characters(text))
            for entry, text in zip(
                (entry for entry in entries if entry.id in front_ids),
                front,
                strict=True,
            )
        ],
        kind=decoded.kind,
        encoding=decoded.encoding,
        sample=sample,
        file_hash=checksum,
        token=token,
        entries=entries,
        heading_candidates=decoded.heading_candidates,
        report=report,
        choices=upload.choices,
    )
    marks: list[LayoutMark] = []
    versions: list[dict[str, object]] = []
    for plan, chapter in zip(scenes, chapters, strict=True):
        if any(
            len(value) > 500
            for value in (chapter.heading, chapter.volume_heading)
            if value is not None
        ):
            raise AppError("import.heading_limit", 422)
        mark = LayoutMark(
            scene_id=uuid5(preview.import_id, str(plan.position)),
            start="continue"
            if chapter.continuation
            else ("volume" if chapter.volume_heading is not None else "chapter"),
            heading=chapter.heading,
            volume_heading=chapter.volume_heading,
            numbered=chapter.numbered,
        )
        marks.append(mark)
        if confirming:
            version = VersionText.model_validate(
                {"text": chapter.text}, context=STORED_TEXT
            )
            versions.append(
                {
                    "scene_id": mark.scene_id,
                    "format": "prose",
                    "origin": "imported",
                    "saved_as": "imported",
                    "parent_ids": [],
                    "ever_chosen": True,
                    "title": plan.title,
                    "content": version.model_dump(mode="json"),
                    "char_count": len(chapter.text),
                    "text_hash": hash_text(chapter.text),
                    "manifest": {
                        "import_mark_hash": hash_text(mark.model_dump_json()),
                        "import_chapter": plan.entry_id if chapter.numbered else None,
                    },
                    "import_id": preview.import_id,
                }
            )
    return Prepared(
        preview,
        chapters,
        front,
        marks,
        versions,
        {chapter.entry_id for chapter in chapters if chapter.numbered},
        hashlib.sha256(claims).hexdigest(),
        matching_token,
    ), upload


def check_acceptance(report: ImportReport, upload: Upload) -> None:
    difference = report.figures.difference
    if (
        difference
        or report.entries_with_difference
        or report.difference_outside_entries
        or upload.accepted_difference is not None
    ) and upload.accepted_difference != difference:
        raise AppError("import.difference_unaccepted", 422, {"difference": difference})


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
