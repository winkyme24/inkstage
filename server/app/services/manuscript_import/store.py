from collections.abc import Callable
from uuid import UUID, uuid4

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.services.manuscript_import.data import (
    ImportedManuscript,
    ManuscriptEntryKind,
    Prepared,
    RemovedManuscript,
)
from app.services.output_data import (
    LayoutChange,
    LayoutMark,
    NovelLayoutSettings,
    ReadingScene,
)
from app.services.output_grouping import chapters
from app.services.output_layouts import Layout, OutputLayouts
from app.services.scene_data import SceneBrief, VersionText, hash_text
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore


def mark_digest(mark: LayoutMark) -> str:
    return hash_text(mark.model_dump_json())


async def _reading_order(store: SceneStore) -> list[ReadingScene]:
    return [
        ReadingScene(scene.id, scene.title)
        for scene in await store.list_scenes()
        if scene.narrative_pos is not None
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


async def confirm_manuscript(
    store: SceneStore,
    prepared: Prepared,
    after_scene_id: UUID | None,
    fallback_title: Callable[[ManuscriptEntryKind, int], str],
) -> ImportedManuscript:
    import_id = uuid4()
    layouts = OutputLayouts(store.session, store.project)
    previous = await layouts.get("novel")
    before = await _reading_order(store)
    positions = await store.manuscript_positions(len(prepared.chapters), after_scene_id)
    scenes: list[UUID] = []
    marks: list[LayoutMark] = []
    versions = SceneVersions(store)
    for number, (position, chapter) in enumerate(
        zip(positions, prepared.chapters, strict=True), 1
    ):
        scene = await store.manuscript_scene(
            chapter.title or fallback_title(chapter.kind, number), position
        )
        mark = LayoutMark(
            scene_id=scene.id,
            start="continue"
            if chapter.continuation
            else ("volume" if chapter.volume_heading is not None else "chapter"),
            heading=chapter.heading,
            volume_heading=chapter.volume_heading,
            numbered=chapter.numbered,
        )
        await versions.choose_imported_text(
            scene,
            VersionText.model_validate({"text": chapter.text}, context=STORED_TEXT),
            import_id,
            mark_digest(mark),
        )
        scenes.append(scene.id)
        marks.append(mark)
    novel_settings = previous.settings
    assert isinstance(novel_settings, NovelLayoutSettings)
    settings = novel_settings.model_copy(
        update={
            "imported_front_matter": [
                *novel_settings.imported_front_matter,
                *prepared.front_matter,
            ],
        }
    )
    updated, _ = await layouts.save(
        "novel",
        settings,
        [*previous.marks, *marks],
        previous.revision,
    )
    layout_changes = _changed_memberships(
        before, previous, await _reading_order(store), updated
    )
    return ImportedManuscript(
        import_id=import_id,
        scene_ids=scenes,
        report=prepared.preview.report,
        layout_changes=layout_changes,
    )


async def remove_manuscript(store: SceneStore, import_id: UUID) -> RemovedManuscript:
    versions = SceneVersions(store)
    records = await versions.manuscript_records(import_id)
    if not records:
        raise AppError("not_found", 404)
    layouts = OutputLayouts(store.session, store.project)
    previous = await layouts.get("novel")
    before = await _reading_order(store)
    marks = {mark.scene_id: mark for mark in previous.marks}
    screenplay_marks = {
        mark.scene_id for mark in (await layouts.get("screenplay")).marks
    }
    live = {scene.id: scene for scene in await store.list_scenes()}
    removed: list[UUID] = []
    kept: list[UUID] = []
    changes: list[LayoutChange] = []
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
            or await store.has_manuscript_links(scene.id)
            or await versions.has_other_writing(scene.id, record.id)
        ):
            kept.append(scene.id)
        else:
            removed.append(scene.id)
    if removed:
        removed_ids = set(removed)
        await layouts.save(
            "novel",
            previous.settings,
            [mark for mark in previous.marks if mark.scene_id not in removed_ids],
            previous.revision,
        )
        for identifier in removed:
            await store.delete(identifier, live[identifier].revision)
            changes.extend(store.layout_changes)
        new_layout = await layouts.get("novel")
        changes.extend(
            _changed_memberships(
                before, previous, await _reading_order(store), new_layout
            )
        )
    return RemovedManuscript(
        removed_scene_ids=removed,
        kept_scene_ids=kept,
        layout_changes=changes,
    )
