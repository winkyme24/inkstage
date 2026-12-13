import hashlib
import hmac
import json
from collections import Counter
from collections.abc import Callable
from uuid import NAMESPACE_OID, UUID, uuid5

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.services.manuscript_import.data import (
    ManuscriptPreview,
    PlannedFrontMatter,
    PlannedScene,
    Prepared,
)
from app.services.manuscript_import.reader_data import (
    ImportReport,
    ManuscriptEntryKind,
    ReaderPlan,
    characters,
)
from app.services.manuscript_import.upload import Upload
from app.services.output_data import LayoutMark
from app.services.scene_data import VersionText, hash_text


def prepare(
    upload: Upload,
    manuscript: ReaderPlan,
    key: bytes,
    owner: UUID,
    project: UUID,
    *,
    fallback_title: Callable[[ManuscriptEntryKind, int], str] | None = None,
    confirming: bool = False,
) -> Prepared:
    entries, report, chapters, front = (
        manuscript.entries,
        manuscript.report,
        manuscript.chapters,
        manuscript.front_matter,
    )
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
            "kind": manuscript.kind,
            "encoding": manuscript.encoding,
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
    parts = Counter(chapter.entry_id for chapter in chapters)
    seen: Counter[int] = Counter()
    scenes: list[PlannedScene] = []
    for position, (chapter, character_count) in enumerate(
        zip(chapters, manuscript.scene_characters, strict=True), 1
    ):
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
                characters=character_count,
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
        kind=manuscript.kind,
        encoding=manuscript.encoding,
        sample=manuscript.sample,
        file_hash=checksum,
        token=token,
        entries=entries,
        heading_candidates=manuscript.heading_candidates,
        report=report,
        choices=upload.choices,
    )
    marks: list[LayoutMark] = []
    versions: list[dict[str, object]] = []
    for plan, chapter in zip(scenes, chapters, strict=True):
        mark = LayoutMark(
            scene_id=uuid5(preview.import_id, str(plan.position)),
            start="continue"
            if chapter.continuation
            else ("volume" if chapter.volume_heading is not None else "chapter"),
            # An explicit blank suppresses the export's scene-title fallback.
            heading=""
            if not chapter.continuation
            and not chapter.numbered
            and chapter.heading is None
            else chapter.heading,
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
                    "format": "prose",
                    "version_number": 1,
                    "origin": "imported",
                    "saved_as": "imported",
                    "parent_ids": [],
                    "ever_chosen": True,
                    "title": plan.title,
                    "content": version.model_dump(mode="json"),
                    "char_count": len(chapter.text),
                    "text_hash": hash_text(chapter.text),
                }
            )
    return Prepared(
        preview=preview,
        front_matter=front,
        marks=marks,
        versions=versions,
        numbered_entries={chapter.entry_id for chapter in chapters if chapter.numbered},
        claims_hash=hashlib.sha256(claims).hexdigest(),
        matching_token=matching_token,
        submitted_token=upload.token,
        accepted_difference=upload.accepted_difference,
    )


def check_acceptance(report: ImportReport, accepted_difference: int | None) -> None:
    difference = report.figures.difference
    if (
        difference
        or report.entries_with_difference
        or report.difference_outside_entries
        or accepted_difference is not None
    ) and accepted_difference != difference:
        raise AppError("import.difference_unaccepted", 422, {"difference": difference})
