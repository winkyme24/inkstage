from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import OutputLayout, Project, Scene
from app.services.entity_data import invalid_field
from app.services.output_data import (
    OUTPUT_FORMS,
    ActRecord,
    LayoutAct,
    LayoutChange,
    LayoutMark,
    LayoutSettings,
    NovelLayoutSettings,
    OutputForm,
    ReadingScene,
    ScreenplayLayoutSettings,
)
from app.services.output_grouping import (
    leave_out_without_group_changes,
    revise_grouping,
)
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


@dataclass(frozen=True)
class ImportedLayout:
    layout: Layout
    records: list[ActRecord]
    created_at: datetime | None


_MANUSCRIPT_RECEIPTS = "_manuscript_receipts"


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
        settings_type = (
            NovelLayoutSettings if form == "novel" else ScreenplayLayoutSettings
        )
        if row is None:
            return Layout(settings_type(), [])
        return Layout(
            settings_type.model_validate(
                {
                    key: value
                    for key, value in row.settings.items()
                    if key != _MANUSCRIPT_RECEIPTS
                },
                context=STORED_TEXT,
            ),
            [
                LayoutMark.model_validate(mark, context=STORED_TEXT)
                for mark in row.marks
            ],
            row.revision,
        )

    @staticmethod
    def _manuscript_receipts(row: OutputLayout | None) -> dict[str, object]:
        stored = row.settings.get(_MANUSCRIPT_RECEIPTS) if row is not None else None
        return dict(stored) if isinstance(stored, dict) else {}

    async def manuscript_receipts(self) -> dict[str, object]:
        return self._manuscript_receipts((await self._rows()).get("novel"))

    async def get(self, form: OutputForm) -> Layout:
        layout = self._layout((await self._rows()).get(form), form)
        known = await self._known_scenes()
        return Layout(
            layout.settings,
            [mark for mark in layout.marks if mark.scene_id in known],
            layout.revision,
        )

    async def _known_scenes(self) -> set[UUID]:
        return {
            row.id
            for row in await self.scenes.list(
                limit=None, options=(load_only(Scene.id, raiseload=True),)
            )
        }

    @staticmethod
    def _records(row: OutputLayout | None, known: set[UUID]) -> dict[UUID, ActRecord]:
        if row is None:
            return {}
        records = (
            ActRecord.model_validate(item, context=STORED_TEXT)
            for item in row.act_records
        )
        return {item.scene_id: item for item in records if item.scene_ids() <= known}

    async def _order(self) -> list[ReadingScene]:
        return [
            ReadingScene(row.id, row.title)
            for row in await self.scenes.list(
                limit=None,
                extra=(Scene.deleted_at.is_(None), Scene.narrative_pos.is_not(None)),
                order_by=(Scene.narrative_pos.asc(), Scene.id.asc()),
                options=(load_only(Scene.id, Scene.title, raiseload=True),),
            )
        ]

    async def snapshot(self) -> LayoutSnapshot:
        rows = await self._rows()
        return LayoutSnapshot(rows, await self._order() if rows else [])

    async def _write(
        self,
        form: OutputForm,
        row: OutputLayout | None,
        layout: Layout,
        records: dict[UUID, ActRecord],
        manuscript_receipts: dict[str, object] | None = None,
    ) -> None:
        settings = layout.settings.model_dump(mode="json")
        if manuscript_receipts is None:
            manuscript_receipts = self._manuscript_receipts(row)
        if manuscript_receipts:
            settings[_MANUSCRIPT_RECEIPTS] = manuscript_receipts
        values = {
            "settings": settings,
            "marks": [mark.model_dump(mode="json") for mark in layout.marks],
            "act_records": [
                record.model_dump(mode="json") for record in records.values()
            ],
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
        manuscript_receipts: dict[str, object] | None = None,
    ) -> tuple[Layout, list[LayoutChange]]:
        from app.services.scenes import check_revision

        await self._lock()
        row = (await self._rows()).get(form)
        old = self._layout(row, form)
        check_revision(old.revision, revision)
        known = await self._known_scenes()
        self._validate(form, settings, marks, known)
        records = self._records(row, known)
        current = {mark.scene_id: mark for mark in old.marks}
        submitted = {mark.scene_id: mark for mark in marks}
        toggled = {}
        for identifier in current.keys() | submitted.keys():
            baseline = current.get(identifier, LayoutMark(scene_id=identifier))
            desired = submitted.get(identifier, LayoutMark(scene_id=identifier))
            if baseline.left_out == desired.left_out:
                continue
            toggled[identifier] = desired.left_out
            before_toggle = desired.model_copy(update={"left_out": baseline.left_out})
            if identifier not in current and before_toggle == baseline:
                submitted.pop(identifier, None)
            else:
                submitted[identifier] = before_toggle

        notices: list[LayoutChange] = []
        order = await self._order() if toggled else []
        if toggled and not leave_out_without_group_changes(
            form, order, submitted, records, toggled
        ):
            for scene in order:
                if scene.id in toggled:
                    notices.extend(
                        revise_grouping(
                            form,
                            scene.id,
                            order,
                            order,
                            submitted,
                            records,
                            act="leave_out" if toggled.pop(scene.id) else "bring_back",
                        )
                    )
            for identifier, left_out in toggled.items():
                notices.extend(
                    revise_grouping(
                        form,
                        identifier,
                        order,
                        order,
                        submitted,
                        records,
                        act="leave_out" if left_out else "bring_back",
                    )
                )
        layout = Layout(settings, list(submitted.values()), revision + 1)
        await self._write(form, row, layout, records, manuscript_receipts)
        return layout, notices

    @staticmethod
    def _validate(
        form: OutputForm,
        settings: LayoutSettings,
        marks: list[LayoutMark],
        known: set[UUID],
    ) -> None:
        if settings.form != form:
            raise invalid_field("body.settings.form", "layout_form")
        if len({mark.scene_id for mark in marks}) != len(marks):
            raise invalid_field("body.marks", "duplicate_id")
        if any(mark.scene_id not in known for mark in marks):
            raise invalid_field("body.marks", "reference_missing")

    async def import_layouts(self, imports: list[ImportedLayout]) -> None:
        from app.services.scenes import check_revision

        if not imports:
            return
        await self._lock()
        existing = await self._rows()
        known = await self._known_scenes()
        rows: list[dict[str, object]] = []
        for item in imports:
            layout = item.layout
            form = layout.settings.form
            row = existing.get(form)
            check_revision(row.revision if row is not None else 0, 0)
            self._validate(form, layout.settings, layout.marks, known)
            if len(item.records) != len({record.scene_id for record in item.records}):
                raise invalid_field("body.act_records", "duplicate_id")
            if any(not record.scene_ids() <= known for record in item.records):
                raise invalid_field("body.act_records", "reference_missing")
            rows.append(
                {
                    "form": form,
                    "settings": layout.settings.model_dump(mode="json"),
                    "marks": [mark.model_dump(mode="json") for mark in layout.marks],
                    "act_records": [
                        record.model_dump(mode="json") for record in item.records
                    ],
                    "revision": 1,
                    "created_at": item.created_at,
                }
            )
        await self.rows.create_many(rows)

    async def erase_act_records(self, scene_id: UUID) -> None:
        for row in (await self._rows()).values():
            records = [
                item
                for item in row.act_records
                if scene_id
                not in ActRecord.model_validate(item, context=STORED_TEXT).scene_ids()
            ]
            if len(records) != len(row.act_records):
                await self.rows.update(
                    row.id,
                    act_records=records,
                    revision=row.revision + 1,
                    updated_at=utc_now(),
                )

    async def scene_changed(
        self, before: LayoutSnapshot, scene_id: UUID, *, act: LayoutAct
    ) -> list[LayoutChange]:
        if not before.layouts:
            return []
        order = await self._order()
        known = await self._known_scenes()
        notices: list[LayoutChange] = []
        for form, row in before.layouts.items():
            layout = self._layout(row, form)
            marks = {mark.scene_id: mark for mark in layout.marks}
            records = self._records(row, known)
            prior = records.copy()
            notices.extend(
                revise_grouping(
                    form, scene_id, before.order, order, marks, records, act=act
                )
            )
            if list(marks.values()) != layout.marks or records != prior:
                await self._write(
                    form,
                    row,
                    Layout(layout.settings, list(marks.values()), row.revision + 1),
                    records,
                )
        return notices
