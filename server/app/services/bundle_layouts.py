from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Project
from app.services.bundle_data import BundleLayout, DroppedReference
from app.services.output_data import (
    ActRecord,
    ImportNeighbour,
    ImportRestore,
    LayoutMark,
    MarkChange,
    Neighbours,
)
from app.services.output_layouts import ImportedLayout, Layout, OutputLayouts


async def export_layouts(
    session: AsyncSession,
    project: Project,
    scenes: set[UUID],
    dropped: list[DroppedReference],
) -> list[BundleLayout]:
    store = OutputLayouts(session, project)
    layouts: list[BundleLayout] = []
    for form, row in sorted(
        (await store._rows()).items(), key=lambda item: (item[1].created_at, item[1].id)
    ):
        layout = store._layout(row, form)
        layouts.append(
            BundleLayout.model_construct(
                id=row.id,
                form=form,
                created_at=row.created_at,
                marks=[
                    mark
                    for mark in layout.marks
                    if _included(
                        row.id, "marks.scene_id", {mark.scene_id}, scenes, dropped
                    )
                ],
                settings=layout.settings,
                act_records=list(store._records(row, scenes).values()),
            )
        )
    return layouts


def _included(
    record: UUID,
    field: str,
    references: set[UUID],
    scenes: set[UUID],
    dropped: list[DroppedReference],
) -> bool:
    missing = references - scenes
    dropped.extend(
        DroppedReference(record=record, field=field, target=target)
        for target in sorted(missing)
    )
    return not missing


async def import_layouts(
    store: OutputLayouts,
    rows: list[BundleLayout],
    scenes: dict[UUID, UUID],
    dropped: list[DroppedReference],
) -> None:
    known = set(scenes)

    def remap_mark(mark: LayoutMark) -> LayoutMark:
        return mark.model_copy(update={"scene_id": scenes[mark.scene_id]})

    def remap_position(position: Neighbours | None) -> Neighbours | None:
        if position is None:
            return None
        return Neighbours(
            left=scenes[position.left] if position.left is not None else None,
            right=scenes[position.right] if position.right is not None else None,
        )

    def remap_guard(guard: ImportNeighbour | None) -> ImportNeighbour | None:
        if guard is None:
            return None
        return ImportNeighbour(
            original=remap_mark(guard.original) if guard.original else None,
            remaining=remap_mark(guard.remaining) if guard.remaining else None,
            removed=guard.removed,
        )

    def remap_record(item: ActRecord) -> ActRecord:
        return ActRecord(
            scene_id=scenes[item.scene_id],
            act=item.act,
            before=remap_position(item.before),
            after=remap_position(item.after),
            marks=[
                MarkChange(
                    scene_id=scenes[change.scene_id],
                    before=remap_mark(change.before) if change.before else None,
                    after=remap_mark(change.after) if change.after else None,
                )
                for change in item.marks
            ],
            import_restore=ImportRestore(
                left=remap_guard(item.import_restore.left),
                right=remap_guard(item.import_restore.right),
                chapter_start=scenes[item.import_restore.chapter_start]
                if item.import_restore.chapter_start is not None
                else None,
            )
            if item.import_restore is not None
            else None,
            import_offer=remap_mark(item.import_offer) if item.import_offer else None,
        )

    imports = []
    for row in rows:
        marks = [
            remap_mark(mark)
            for mark in row.marks
            if _included(row.id, "marks.scene_id", {mark.scene_id}, known, dropped)
        ]
        records = [
            remap_record(item) for item in row.act_records if item.scene_ids() <= known
        ]
        imports.append(
            ImportedLayout(Layout(row.settings, marks), records, row.created_at)
        )
    await store.import_layouts(imports)
