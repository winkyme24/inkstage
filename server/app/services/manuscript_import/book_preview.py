from uuid import uuid5

from app.core.errors import AppError
from app.outputs.contracts import OutputContext, OutputScenes
from app.outputs.novel import analyse
from app.services.manuscript_import.data import Prepared
from app.services.output_layouts import OutputLayouts
from app.services.scene_assembly import AssemblyReport, AssemblyScene
from app.services.scenes import SceneStore


async def fill_book_headings(store: SceneStore, prepared: Prepared) -> None:
    """Resolve the input plan against the same book rules used by export."""
    preview = prepared.preview
    if not preview.scenes:
        return
    layout = await OutputLayouts(store.session, store.project).get("novel")
    placed = [
        AssemblyScene(scene.id, scene.title, True, None)
        for scene in await store.list_scenes()
        if scene.narrative_pos is not None
    ]
    planned = [
        AssemblyScene(
            uuid5(preview.import_id, str(item.position)), item.title, True, None
        )
        for item in preview.scenes
    ]
    marks = layout.marks
    existing = {scene.id for scene in placed} | {mark.scene_id for mark in marks}
    if not any(scene.id in existing for scene in planned):
        anchor = preview.choices.after_scene_id
        index = len(placed)
        if anchor is not None:
            found = next(
                (i for i, scene in enumerate(placed) if scene.id == anchor), None
            )
            if found is None:
                raise AppError("not_found", 404)
            index = found + 1
        placed[index:index] = planned
        marks = [
            *marks,
            *(
                mark.model_copy(update={"scene_id": scene.id})
                for mark, scene in zip(prepared.marks, planned, strict=True)
            ),
        ]
    placed_ids = tuple(scene.id for scene in placed)
    book = analyse(
        OutputContext(
            store.project.id,
            store.project.name,
            store.project.writing_language,
            "novel",
            layout.settings,
            tuple(marks),
            OutputScenes(
                tuple(placed), AssemblyReport(), placed_ids, placed_ids
            ),
            {},
        )
    )
    headings = {
        scene.id: (chapter.heading, chapter.volume[1] if chapter.volume else None)
        for chapter in book.chapters
        for scene in chapter.scenes
    }
    for item, scene in zip(preview.scenes, planned, strict=True):
        if scene.id in headings:
            item.book_heading, item.book_volume = headings[scene.id]
