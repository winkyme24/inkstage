from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Project
from app.services.bundle_data import BundleLayout, DroppedReference
from app.services.output_data import Handoff, LayoutMark, Transfer
from app.services.output_layouts import OutputLayouts


async def export_layouts(
    session: AsyncSession,
    project: Project,
    scenes: set[UUID],
    dropped: list[DroppedReference],
) -> list[BundleLayout]:
    store = OutputLayouts(session, project)
    layouts: list[BundleLayout] = []
    for form, row in (await store._rows()).items():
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
                settings=layout.settings.model_copy(
                    update={
                        "handoffs": [
                            item
                            for item in layout.settings.handoffs
                            if _included(
                                row.id,
                                "settings.handoffs",
                                item.scene_ids(),
                                scenes,
                                dropped,
                            )
                        ],
                    }
                ),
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

    def remap_history(item: Handoff) -> Handoff:
        return item.model_copy(
            update={
                "original": remap_mark(item.original),
                "left": scenes[item.left] if item.left else None,
                "right": scenes[item.right] if item.right else None,
                "transfers": [
                    Transfer(
                        before=remap_mark(transfer.before) if transfer.before else None,
                        after=remap_mark(transfer.after),
                    )
                    for transfer in item.transfers
                ],
            }
        )

    for row in rows:
        marks = [
            remap_mark(mark)
            for mark in row.marks
            if _included(row.id, "marks.scene_id", {mark.scene_id}, known, dropped)
        ]
        history = [
            remap_history(item)
            for item in row.settings.handoffs
            if _included(row.id, "settings.handoffs", item.scene_ids(), known, dropped)
        ]
        await store.save(
            row.form,
            row.settings.model_copy(update={"handoffs": history}),
            marks,
            0,
            importing=True,
        )
