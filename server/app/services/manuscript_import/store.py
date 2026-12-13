import hmac
import json
from collections import defaultdict
from datetime import datetime
from uuid import UUID, uuid5

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import Scene, SceneVersion
from app.services.entity_data import StrictFields
from app.services.manuscript_import.data import (
    ImportedManuscript,
    ManuscriptImportSummary,
    Prepared,
    RemovedManuscript,
)
from app.services.manuscript_import.prepare import check_acceptance
from app.services.manuscript_import.upload import Upload
from app.services.output_data import (
    LayoutChange,
    LayoutMark,
    NovelLayoutSettings,
    ReadingScene,
)
from app.services.output_grouping import chapters
from app.services.output_layouts import Layout, OutputLayouts
from app.services.scene_data import SceneBrief, hash_text
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore


def mark_digest(mark: LayoutMark) -> str:
    return hash_text(mark.model_dump_json())


def _reading_order(scenes: list[Scene]) -> list[ReadingScene]:
    return [
        ReadingScene(scene.id, scene.title)
        for scene in scenes
        if scene.narrative_pos is not None and scene.deleted_at is None
    ]


def _changed_memberships(
    old_order: list[ReadingScene],
    old_layout: Layout,
    new_order: list[ReadingScene],
    new_layout: Layout,
) -> list[LayoutChange]:
    old = chapters(
        old_order, {mark.scene_id: mark for mark in old_layout.marks}, "novel"
    )
    marks = {mark.scene_id: mark for mark in new_layout.marks}
    titles = {scene.id: scene.title for scene in new_order}
    new = chapters(new_order, marks, "novel")
    notices: list[LayoutChange] = []
    for identifier in old.keys() & new.keys():
        before, after = old[identifier], new[identifier]
        if (before.first, before.volume) == (after.first, after.volume):
            continue
        volume = marks.get(after.volume) if after.volume is not None else None
        title = (
            volume.volume_heading or volume.volume_title or titles.get(volume.scene_id)
            if volume is not None
            else None
        )
        notices.append(
            LayoutChange(
                form="novel",
                code="chapter_changed"
                if before.first != after.first
                else "volume_changed",
                scene_id=identifier,
                other_scene_id=after.first,
                chapter=after.name,
                volume=title,
            )
        )
    order = {scene.id: index for index, scene in enumerate(new_order)}
    return sorted(notices, key=lambda notice: order[notice.scene_id])


class Receipt(StrictFields):
    created_at: datetime
    chapter_count: int
    changes: list[LayoutChange]
    claims_hash: str | None = None
    removed: bool = False
    front_hash: str | None = None
    front_count: int = 0
    front_end: int | None = None
    front_prefix_hash: str | None = None


def _front_digest(entries: list[str]) -> str:
    return hash_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")))


def _front_start(receipt: Receipt, front: list[str]) -> int | None:
    if receipt.front_hash is None:
        return None
    end = receipt.front_end
    if end is not None:
        if (
            end <= len(front)
            and _front_digest(front[:end]) == receipt.front_prefix_hash
        ):
            return end - receipt.front_count
        return None
    # Older receipts only identify a range by its contents.
    matches = [
        index
        for index in range(len(front) - receipt.front_count + 1)
        if _front_digest(front[index : index + receipt.front_count])
        == receipt.front_hash
    ]
    return matches[0] if len(matches) == 1 else None


def _receipt(
    import_id: UUID,
    data: Receipt,
    records: list[SceneVersion],
    live_ids: set[UUID],
    prepared: Prepared,
) -> ImportedManuscript:
    scene_ids = [record.scene_id for record in records]
    return ImportedManuscript(
        import_id=import_id,
        scene_ids=scene_ids,
        remaining_scene_ids=[
            scene_id for scene_id in scene_ids if scene_id in live_ids
        ],
        report=prepared.preview.report,
        layout_changes=data.changes,
    )


def _active_id(receipts: dict[str, object], import_id: UUID) -> UUID:
    while (data := receipts.get(str(import_id))) is not None:
        if not Receipt.model_validate(data).removed:
            break
        import_id = uuid5(import_id, "reimport")
    return import_id


async def next_manuscript_id(store: SceneStore, token_id: UUID) -> UUID:
    receipts = await OutputLayouts(store.session, store.project).manuscript_receipts()
    return _active_id(receipts, token_id)


async def list_manuscripts(store: SceneStore) -> list[ManuscriptImportSummary]:
    groups: dict[UUID, list[SceneVersion]] = defaultdict(list)
    for record in await SceneVersions(store).manuscript_records():
        assert record.import_id is not None
        groups[record.import_id].append(record)
    live = {row.id for row in await store.list_scenes()}
    result: list[ManuscriptImportSummary] = []
    for import_key, value in (
        await OutputLayouts(store.session, store.project).manuscript_receipts()
    ).items():
        import_id = UUID(import_key)
        receipt = Receipt.model_validate(value)
        records = groups[import_id]
        remaining = [record for record in records if record.scene_id in live]
        remaining_chapters = {
            chapter
            for record in remaining
            if type(chapter := record.manifest.get("import_chapter")) is int
        }
        result.append(
            ManuscriptImportSummary(
                import_id=import_id,
                removed=receipt.removed,
                created_at=receipt.created_at,
                chapter_count=receipt.chapter_count,
                remaining_chapter_count=len(remaining_chapters),
                scene_count=len(records),
                remaining_scene_count=len(remaining),
            )
        )
    return sorted(
        result, key=lambda entry: (entry.created_at, entry.import_id), reverse=True
    )


async def confirm_manuscript(
    store: SceneStore, token_id: UUID, prepared: Prepared, upload: Upload
) -> ImportedManuscript:
    layouts = OutputLayouts(store.session, store.project)
    versions = SceneVersions(store)
    receipts = await layouts.manuscript_receipts()
    if not prepared.matching_token:
        raw = receipts.get(str(token_id))
        claims = Receipt.model_validate(raw).claims_hash if raw is not None else None
        if claims is None or not hmac.compare_digest(claims, prepared.claims_hash):
            raise AppError("import.preview_changed", 409)
    check_acceptance(prepared.preview.report, upload)
    import_id = _active_id(receipts, token_id)
    if (previous_receipt := receipts.get(str(import_id))) is not None:
        return _receipt(
            import_id,
            Receipt.model_validate(previous_receipt),
            await versions.manuscript_records(import_id),
            {scene.id for scene in await store.list_scenes()},
            prepared,
        )
    if not prepared.chapters and not prepared.front_matter:
        raise AppError("import.no_selection", 422)
    if import_id != prepared.preview.import_id:
        for item, mark, row in zip(
            prepared.preview.scenes, prepared.marks, prepared.versions, strict=True
        ):
            mark.scene_id = uuid5(import_id, str(item.position))
            row.update(
                scene_id=mark.scene_id,
                import_id=import_id,
                manifest={
                    "import_mark_hash": mark_digest(mark),
                    "import_chapter": item.entry_id
                    if item.entry_id in prepared.numbered_entries
                    else None,
                },
            )
    previous = await layouts.get("novel")
    settings = previous.settings
    assert isinstance(settings, NovelLayoutSettings)
    front = [*settings.imported_front_matter, *prepared.front_matter]
    if len(front) > 20 or any(len(entry) > 30_000 for entry in front):
        raise AppError("import.front_matter_limit", 422)
    settings = settings.model_copy(update={"imported_front_matter": front})
    placed, index, positions = await store.manuscript_positions(
        len(prepared.chapters), prepared.preview.choices.after_scene_id
    )
    empty_brief = SceneBrief().model_dump(mode="json")
    await store.all.create_many(
        [
            {
                "id": mark.scene_id,
                "title": item.title,
                "narrative_pos": position,
                "status": "draft",
                "brief": empty_brief,
            }
            for mark, item, position in zip(
                prepared.marks, prepared.preview.scenes, positions, strict=True
            )
        ]
    )
    await versions.choose_imported_texts(prepared.versions)
    marks = [*previous.marks, *prepared.marks]
    updated = Layout(settings, marks)
    inserted = [
        ReadingScene(mark.scene_id, item.title)
        for mark, item in zip(prepared.marks, prepared.preview.scenes, strict=True)
    ]
    left, right = _reading_order(placed[:index]), _reading_order(placed[index:])
    notices = _changed_memberships(
        [*left, *right], previous, [*left, *inserted, *right], updated
    )
    # The report and heading text are never persisted as part of a receipt.
    changes = [
        notice.model_copy(update={"chapter": None, "volume": None})
        for notice in notices
    ]
    receipt = Receipt(
        created_at=utc_now(),
        claims_hash=prepared.claims_hash,
        chapter_count=sum(
            item.part == 1
            for item in prepared.preview.scenes
            if item.entry_id in prepared.numbered_entries
        ),
        changes=changes,
        front_hash=_front_digest(prepared.front_matter)
        if prepared.front_matter
        else None,
        front_count=len(prepared.front_matter),
        front_end=len(front) if prepared.front_matter else None,
        front_prefix_hash=_front_digest(front) if prepared.front_matter else None,
    )
    receipts[str(import_id)] = receipt.model_dump(mode="json")
    await layouts.save(
        "novel", settings, marks, previous.revision, manuscript_receipts=receipts
    )
    scene_ids = [mark.scene_id for mark in prepared.marks]
    return ImportedManuscript(
        import_id=import_id,
        scene_ids=scene_ids,
        remaining_scene_ids=scene_ids,
        report=prepared.preview.report,
        layout_changes=changes,
    )


async def remove_manuscript(store: SceneStore, import_id: UUID) -> RemovedManuscript:
    versions = SceneVersions(store)
    records = await versions.manuscript_records(import_id)
    layouts = OutputLayouts(store.session, store.project)
    receipts = await layouts.manuscript_receipts()
    raw_receipt = receipts.get(str(import_id))
    if not records and raw_receipt is None:
        raise AppError("not_found", 404)
    previous = await layouts.get("novel")
    scenes = await store.list_scenes()
    before = _reading_order(scenes)
    marks = {mark.scene_id: mark for mark in previous.marks}
    screenplay_marks = {
        mark.scene_id for mark in (await layouts.get("screenplay")).marks
    }
    live = {scene.id: scene for scene in scenes}
    removed: list[UUID] = []
    kept: list[UUID] = []
    changes: list[LayoutChange] = []
    linked = await store.scenes_with_manuscript_links(
        [record.scene_id for record in records]
    )
    other_writing = await versions.scenes_with_other_writing(records)
    for record in records:
        scene = live.get(record.scene_id)
        if scene is None:
            continue
        mark = marks.get(scene.id)
        if (
            scene.revision != 1
            or scene.title != record.title
            or record.note is not None
            or scene.place_id is not None
            or scene.budget_nusd is not None
            or scene.chosen_version_id != record.id
            or scene.id in screenplay_marks
            or mark is None
            or mark_digest(mark) != record.manifest.get("import_mark_hash")
            or SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
            != SceneBrief()
            or scene.id in linked
            or scene.id in other_writing
        ):
            kept.append(scene.id)
        else:
            removed.append(scene.id)
    settings = previous.settings
    assert isinstance(settings, NovelLayoutSettings)
    new_settings = settings
    receipt_changed = False
    if raw_receipt is not None:
        receipt = Receipt.model_validate(raw_receipt)
        receipt_changed = not receipt.removed
        receipt = receipt.model_copy(update={"removed": True})
        front = settings.imported_front_matter
        if (start := _front_start(receipt, front)) is not None:
            end = start + receipt.front_count
            remaining_front = [*front[:start], *front[end:]]
            new_settings = settings.model_copy(
                update={"imported_front_matter": remaining_front},
            )
            for key, value in receipts.items():
                later = Receipt.model_validate(value)
                if (
                    (later_end := later.front_end) is not None
                    and later_end - later.front_count >= end
                    and _front_start(later, front) is not None
                ):
                    adjusted_end = later_end - receipt.front_count
                    receipts[key] = later.model_copy(
                        update={
                            "front_end": adjusted_end,
                            "front_prefix_hash": _front_digest(
                                remaining_front[:adjusted_end]
                            ),
                        }
                    ).model_dump(mode="json")
            receipt = receipt.model_copy(
                update={
                    "front_hash": None,
                    "front_count": 0,
                    "front_end": None,
                    "front_prefix_hash": None,
                },
            )
        receipts[str(import_id)] = receipt.model_dump(mode="json")
    if removed or new_settings != settings or receipt_changed:
        removed_ids = set(removed)
        now = utc_now()
        await store.live.update_many(
            removed, deleted_at=now, updated_at=now, revision=2
        )
        new_layout, _ = await layouts.save(
            "novel",
            new_settings,
            [mark for mark in previous.marks if mark.scene_id not in removed_ids],
            previous.revision,
            manuscript_receipts=receipts,
        )
        changes = _changed_memberships(
            before,
            previous,
            [scene for scene in before if scene.id not in removed_ids],
            new_layout,
        )
    return RemovedManuscript(
        removed_scene_ids=removed,
        kept_scene_ids=kept,
        layout_changes=changes,
    )
