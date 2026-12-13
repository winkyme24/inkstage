from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import OutputLayout, Project, Scene
from app.services.entity_data import invalid_field
from app.services.output_data import (
    OUTPUT_FORMS,
    LayoutChange,
    LayoutMark,
    LayoutSettings,
    OutputForm,
    ReadingScene,
)
from app.services.output_grouping import revise_grouping
from app.services.projects import ProjectChildRepository, project_repository


@dataclass(frozen=True)
class Layout:
    settings: LayoutSettings
    marks: list[LayoutMark]
    revision: int = 0


@dataclass(frozen=True)
class LayoutSnapshot:
    layouts: dict[OutputForm, OutputLayout]
    order: list[ReadingScene]


class OutputLayouts:
    def __init__(self, session: AsyncSession, project: Project) -> None:
        self.session = session
        self.project = project
        self.rows = ProjectChildRepository(session, OutputLayout, project, true())
        self.scenes = ProjectChildRepository(session, Scene, project, true())

    async def _rows(self) -> dict[OutputForm, OutputLayout]:
        by_form = {row.form: row for row in await self.rows.list(limit=None)}
        return {form: by_form[form] for form in OUTPUT_FORMS if form in by_form}

    @staticmethod
    def _layout(row: OutputLayout | None, form: OutputForm) -> Layout:
        if row is None:
            return Layout(
                LayoutSettings(chapter_word="集" if form == "screenplay" else "章"),
                [],
            )
        return Layout(
            LayoutSettings.model_validate(row.settings, context=STORED_TEXT),
            [
                LayoutMark.model_validate(mark, context=STORED_TEXT)
                for mark in row.marks
            ],
            row.revision,
        )

    async def get(self, form: OutputForm) -> Layout:
        layout = self._layout((await self._rows()).get(form), form)
        known = {row.id for row in await self.scenes.list(limit=None)}
        return Layout(
            layout.settings.model_copy(
                update={
                    "handoffs": [
                        item
                        for item in layout.settings.handoffs
                        if item.scene_ids() <= known
                    ],
                }
            ),
            [mark for mark in layout.marks if mark.scene_id in known],
            layout.revision,
        )

    async def _order(self) -> list[ReadingScene]:
        return [
            ReadingScene(row.id, row.title)
            for row in await self.scenes.list(
                limit=None,
                extra=(Scene.deleted_at.is_(None), Scene.narrative_pos.is_not(None)),
                order_by=(Scene.narrative_pos.asc(), Scene.id.asc()),
            )
        ]

    async def snapshot(self) -> LayoutSnapshot:
        rows = await self._rows()
        return LayoutSnapshot(rows, await self._order() if rows else [])

    async def _write(
        self, form: OutputForm, row: OutputLayout | None, layout: Layout
    ) -> None:
        values = {
            "settings": layout.settings.model_dump(mode="json"),
            "marks": [mark.model_dump(mode="json") for mark in layout.marks],
            "revision": layout.revision,
            "updated_at": utc_now(),
        }
        if row is None:
            await self.rows.create(form=form, **values)
        else:
            await self.rows.update(row.id, **values)

    async def _lock(self) -> None:
        await project_repository(self.session, self.project.owner_id).get(
            self.project.id, for_update=True
        )

    async def save(
        self,
        form: OutputForm,
        settings: LayoutSettings,
        marks: list[LayoutMark],
        revision: int,
        *,
        importing: bool = False,
    ) -> tuple[Layout, list[LayoutChange]]:
        from app.services.scenes import check_revision

        await self._lock()
        row = (await self._rows()).get(form)
        old = self._layout(row, form)
        check_revision(old.revision, revision)
        known = {scene.id for scene in await self.scenes.list(limit=None)}
        if len({mark.scene_id for mark in marks}) != len(marks):
            raise invalid_field("body.marks", "duplicate_id")
        if any(mark.scene_id not in known for mark in marks):
            raise invalid_field("body.marks", "reference_missing")
        if importing:
            if any(not item.scene_ids() <= known for item in settings.handoffs):
                raise invalid_field("body.settings.handoffs", "reference_missing")
            layout = Layout(settings, marks, revision + 1)
            await self._write(form, row, layout)
            return layout, []

        current = {mark.scene_id: mark for mark in old.marks}
        submitted = {mark.scene_id: mark for mark in marks}
        history = {item.original.scene_id: item for item in old.settings.handoffs}
        toggled = {
            identifier: desired.left_out
            for identifier in current.keys() | submitted.keys()
            if current.get(identifier, LayoutMark(scene_id=identifier)).left_out
            != (
                desired := submitted.get(identifier, LayoutMark(scene_id=identifier))
            ).left_out
        }
        for identifier, left_out in toggled.items():
            baseline = current.get(identifier, LayoutMark(scene_id=identifier))
            desired = submitted.get(identifier, LayoutMark(scene_id=identifier))
            submitted[identifier] = desired.model_copy(
                update={"left_out": not left_out}
            )
            # Record the previous mark if the same save only toggled exclusion.
            if desired.model_copy(update={"left_out": not left_out}) == baseline:
                submitted[identifier] = baseline
        notices: list[LayoutChange] = []
        if toggled:
            order = await self._order()
            for scene in order:
                if scene.id in toggled:
                    notices.extend(
                        revise_grouping(
                            form,
                            scene.id,
                            order,
                            order,
                            submitted,
                            history,
                            left_out=toggled.pop(scene.id),
                        )
                    )
            for identifier, left_out in toggled.items():
                submitted[identifier] = submitted[identifier].model_copy(
                    update={"left_out": left_out}
                )
        final = settings.model_copy(update={"handoffs": list(history.values())})
        layout = Layout(final, list(submitted.values()), revision + 1)
        await self._write(form, row, layout)
        return layout, notices

    async def scene_changed(
        self, before: LayoutSnapshot, scene_id: UUID
    ) -> list[LayoutChange]:
        if not before.layouts:
            return []
        order = await self._order()
        notices: list[LayoutChange] = []
        for form, row in before.layouts.items():
            layout = self._layout(row, form)
            marks = {mark.scene_id: mark for mark in layout.marks}
            history = {
                item.original.scene_id: item for item in layout.settings.handoffs
            }
            notices.extend(
                revise_grouping(form, scene_id, before.order, order, marks, history)
            )
            settings = layout.settings.model_copy(
                update={"handoffs": list(history.values())}
            )
            if list(marks.values()) != layout.marks or settings != layout.settings:
                await self._write(
                    form, row, Layout(settings, list(marks.values()), row.revision + 1)
                )
        return notices
