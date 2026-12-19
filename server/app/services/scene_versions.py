from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from typing import Literal
from uuid import UUID

from sqlalchemy import Uuid, case, literal, true
from sqlalchemy.orm import defer, load_only

from app.ai.payer import Payers
from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import (
    AssistItem,
    AssistRun,
    Entity,
    ModelCall,
    OutlineNode,
    ProjectRule,
    Scene,
    SceneAdaptation,
    SceneCast,
    SceneDraft,
    SceneVersion,
)
from app.services.assist.context import anchored_scene_ids, run_scene_filter
from app.services.assist.runs import complete, erase, project_runs, run_items
from app.services.entity_data import invalid_field
from app.services.output_layouts import OutputLayouts
from app.services.projects import ProjectChildRepository
from app.services.review.storage import erase_version_findings
from app.services.scene_adaptations import SceneAdaptations
from app.services.scene_data import (
    VERSION_FORMATS,
    DraftMoment,
    DraftText,
    Flavour,
    Origin,
    SavedAs,
    SceneBrief,
    SceneManifest,
    SceneNote,
    SceneTitle,
    Stop,
    VersionFormat,
    VersionText,
    draft_origin,
    hash_text,
)
from app.services.scenes import SceneStore, check_revision


@dataclass(frozen=True)
class MissingDraftParents:
    count: int = 0
    has_model_parent: bool = False


class DraftSource(Enum):
    INHERIT = auto()


async def save_scene_draft_version(
    store: SceneStore,
    scene_id: UUID,
    revision: int,
    *,
    format: VersionFormat = "prose",
    moment: Literal["kept", "base"] = "base",
) -> SceneVersion:
    """Save the checked draft in the caller's write transaction, reusing its version."""
    versions = SceneVersions(store, format)
    scene, draft = await versions._checked_draft(scene_id, revision)
    if draft is None:
        raise AppError("not_found", 404)
    return await versions._snapshot(
        scene,
        versions._draft_text(draft),
        moment,
        missing=versions._missing(draft),
        source_version_id=draft.source_version_id,
    )


class SceneVersions:
    def __init__(self, store: SceneStore, format: VersionFormat = "prose") -> None:
        self.store = store
        self.format = format

    def _versions(
        self, scene_id: UUID, *, erased: bool = False
    ) -> ProjectChildRepository[SceneVersion]:
        visible = (SceneVersion.scene_id == scene_id) & (
            SceneVersion.format == self.format
        )
        if not erased:
            visible &= SceneVersion.erased_at.is_(None)
        return ProjectChildRepository(
            self.store.session, SceneVersion, self.store.project, visible
        )

    def _drafts(self, scene_id: UUID) -> ProjectChildRepository[SceneDraft]:
        return ProjectChildRepository(
            self.store.session,
            SceneDraft,
            self.store.project,
            (SceneDraft.scene_id == scene_id) & (SceneDraft.format == self.format),
        )

    async def _draft(self, scene_id: UUID) -> SceneDraft | None:
        rows = await self._drafts(scene_id).list(limit=1)
        return rows[0] if rows else None

    async def get_draft(
        self, scene_id: UUID, *, deleted: bool = False
    ) -> SceneDraft | None:
        await (self.store.trash if deleted else self.store.live).get(scene_id)
        return await self._draft(scene_id)

    async def get_version(
        self, scene_id: UUID, version_id: UUID, *, deleted: bool = False
    ) -> SceneVersion:
        await (self.store.trash if deleted else self.store.live).get(scene_id)
        return await self._versions(scene_id).get(version_id)

    async def generation_base(self, scene_id: UUID, version_id: UUID) -> SceneVersion:
        # The run already validated the live base. Its tombstone retains the
        # parent link even if the author erases that version during the call.
        return await self._versions(scene_id, erased=True).get(version_id)

    async def history(
        self, scene_id: UUID, *, deleted: bool = False, include_content: bool = True
    ) -> list[SceneVersion]:
        await (self.store.trash if deleted else self.store.live).get(scene_id)
        options = (
            ()
            if include_content
            else (
                defer(SceneVersion.content, raiseload=True),
                defer(SceneVersion.manifest, raiseload=True),
            )
        )
        return await self._versions(scene_id).list(
            limit=None, order_by=(SceneVersion.version_number.desc(),), options=options
        )

    async def _parents(self, scene_id: UUID, ids: list[UUID]) -> list[SceneVersion]:
        repo = self._versions(scene_id, erased=True)
        return [await repo.get(identifier) for identifier in dict.fromkeys(ids)]

    async def _checked_draft(
        self, scene_id: UUID, revision: int
    ) -> tuple[Scene, SceneDraft | None]:
        scene, draft = await self._locked_draft(scene_id)
        check_revision(draft.revision if draft is not None else 0, revision)
        return scene, draft

    async def _locked_draft(self, scene_id: UUID) -> tuple[Scene, SceneDraft | None]:
        await self.store.lock()
        scene = await self.store.live.get(scene_id, for_update=True)
        draft = await self._draft(scene_id)
        if draft is not None:
            draft = await self._drafts(scene_id).get(draft.id, for_update=True)
        return scene, draft

    async def _mark_draft(self, scene: Scene) -> None:
        if scene.status == "idea":
            await self.store.all.update(scene.id, status="draft", updated_at=utc_now())

    async def _write_draft(
        self,
        scene: Scene,
        old: SceneDraft | None,
        data: DraftText,
        *,
        missing: MissingDraftParents = MissingDraftParents(),
        source_version_id: UUID | None | DraftSource = DraftSource.INHERIT,
    ) -> SceneDraft:
        parents = await self._parents(scene.id, data.parent_ids)
        if source_version_id is DraftSource.INHERIT:
            source_version_id = old.source_version_id if old else None
            if source_version_id is None:
                source_version_id = next(
                    (row.source_version_id for row in parents if row.source_version_id),
                    None,
                )
        await self._validate_source(scene.id, source_version_id)
        repo = self._drafts(scene.id)
        values = {
            "text": data.text,
            "text_hash": hash_text(data.text),
            "parent_ids": [str(row.id) for row in parents],
            "missing_parent_count": missing.count,
            "missing_model_parent": missing.has_model_parent,
            "source_version_id": source_version_id,
            "updated_at": utc_now(),
        }
        if old is None:
            row = await repo.create(scene_id=scene.id, format=self.format, **values)
        else:
            row = await repo.update(old.id, revision=old.revision + 1, **values)
        await self._mark_draft(scene)
        return row

    async def save_draft(
        self, scene_id: UUID, revision: int, data: DraftText
    ) -> SceneDraft:
        scene, old = await self._locked_draft(scene_id)
        current = old.revision if old is not None else 0
        if (
            old is not None
            and revision < current
            and old.text == data.text
            and set(data.parent_ids).issubset(map(UUID, old.parent_ids))
        ):
            return old
        check_revision(current, revision)
        if old is not None:
            data = self._with_existing_parents(data, old)
        return await self._write_draft(scene, old, data, missing=self._missing(old))

    @staticmethod
    def _with_existing_parents(data: DraftText, old: SceneDraft) -> DraftText:
        return data.model_copy(
            update={"parent_ids": [*map(UUID, old.parent_ids), *data.parent_ids]}
        )

    @staticmethod
    def _missing(draft: SceneDraft | None) -> MissingDraftParents:
        if draft is None:
            return MissingDraftParents()
        return MissingDraftParents(
            draft.missing_parent_count, draft.missing_model_parent
        )

    async def _insert_version(
        self,
        scene: Scene,
        text: VersionText,
        origin: Origin,
        saved_as: SavedAs,
        parent_ids: list[UUID],
        *,
        flavour: Flavour | None = None,
        title: SceneTitle | None = None,
        stop: Stop | None = None,
        note: SceneNote | None = None,
        created_at: datetime | None = None,
        run: AssistRun | None = None,
        manifest: SceneManifest | None = None,
        identifier: UUID | None = None,
        ever_chosen: bool = False,
        source_version_id: UUID | None = None,
        import_id: UUID | None = None,
        import_mark_hash: str | None = None,
        version_number: int | None = None,
    ) -> SceneVersion:
        await self._validate_source(scene.id, source_version_id)
        if version_number is None:
            # Writers hold the project and scene locks through version insertion.
            previous = await self._versions(scene.id, erased=True).list(
                limit=1,
                extra=(SceneVersion.version_number.is_not(None),),
                order_by=(SceneVersion.version_number.desc(),),
                options=(load_only(SceneVersion.version_number),),
            )
            version_number = ((previous[0].version_number or 0) if previous else 0) + 1
        row = await self._versions(scene.id).create(
            scene_id=scene.id,
            format=self.format,
            version_number=version_number,
            source_version_id=source_version_id,
            import_id=import_id,
            origin=origin,
            saved_as=saved_as,
            parent_ids=[str(value) for value in parent_ids],
            flavour=flavour,
            title=title,
            content=text.model_dump(mode="json"),
            char_count=len(text.text),
            text_hash=hash_text(text.text),
            stop=stop,
            note=note,
            ever_chosen=ever_chosen,
            run_id=run.id if run else None,
            action_id=run.action_id if run else None,
            call_id=manifest.call_id if manifest else None,
            manifest=(
                {"import_mark_hash": import_mark_hash}
                if import_mark_hash is not None
                else manifest.model_dump(mode="json")
                if manifest
                else {}
            ),
            **({"created_at": created_at} if created_at is not None else {}),
            **({"id": identifier} if identifier is not None else {}),
        )
        await self._mark_draft(scene)
        return row

    async def _validate_source(self, scene_id: UUID, source: UUID | None) -> None:
        if source is None:
            return
        if self.format != "screenplay":
            raise invalid_field("body.source_version_id", "reference_missing")
        await (
            SceneVersions(self.store, "prose")
            ._versions(scene_id, erased=True)
            .get(source)
        )

    async def _snapshot(
        self,
        scene: Scene,
        data: DraftText,
        moment: DraftMoment,
        *,
        missing: MissingDraftParents = MissingDraftParents(),
        source_version_id: UUID | None = None,
    ) -> SceneVersion:
        if not data.text:
            raise invalid_field("body.text", "scene_empty_draft")
        versions = await self._versions(scene.id).list(
            limit=None,
            extra=(
                (SceneVersion.origin != "generated") | SceneVersion.ever_chosen,
                SceneVersion.stop.is_(None),
                SceneVersion.text_hash == hash_text(data.text),
            ),
        )
        for version in versions:
            if (
                version.content.get("text") == data.text
                and version.source_version_id == source_version_id
            ):
                return version
        parents = await self._parents(scene.id, data.parent_ids)
        origin = draft_origin(
            len(parents) + missing.count,
            missing.has_model_parent
            or any(parent.origin not in {"author", "imported"} for parent in parents),
        )
        return await self._insert_version(
            scene,
            VersionText.model_validate({"text": data.text}, context=STORED_TEXT),
            origin,
            moment,
            [row.id for row in parents],
            source_version_id=source_version_id,
        )

    @staticmethod
    def _draft_text(draft: SceneDraft) -> DraftText:
        return DraftText.model_validate(
            {"text": draft.text, "parent_ids": draft.parent_ids}, context=STORED_TEXT
        )

    async def snapshot_draft(
        self, scene_id: UUID, revision: int, moment: Literal["kept", "base"]
    ) -> SceneVersion:
        return await save_scene_draft_version(
            self.store, scene_id, revision, format=self.format, moment=moment
        )

    async def replace_draft(
        self,
        scene_id: UUID,
        revision: int,
        *,
        from_version: UUID | None = None,
        mixed: DraftText | None = None,
    ) -> SceneDraft:
        scene, old = await self._checked_draft(scene_id, revision)
        if (from_version is None) == (mixed is None):
            raise invalid_field("body", "scene_draft_source")
        if from_version is not None:
            version = await self._versions(scene_id).get(from_version)
            data = DraftText.model_validate(
                {"text": version.content["text"], "parent_ids": [version.id]},
                context=STORED_TEXT,
            )
        else:
            assert mixed is not None
            data = mixed
        if old is not None and old.text:
            await self._snapshot(
                scene,
                self._draft_text(old),
                "before_replace",
                missing=self._missing(old),
                source_version_id=old.source_version_id,
            )
        return await self._write_draft(
            scene,
            old,
            data,
            source_version_id=version.source_version_id
            if from_version is not None
            else DraftSource.INHERIT,
        )

    async def resolve_conflict(
        self, scene_id: UUID, revision: int, local: DraftText, *, keep_mine: bool
    ) -> tuple[SceneDraft, SceneVersion | None]:
        scene, old = await self._checked_draft(scene_id, revision)
        if old is None:
            raise AppError("not_found", 404)
        missing = self._missing(old)
        local = self._with_existing_parents(local, old)
        if keep_mine:
            archived = None
            if old.text:
                archived = await self._snapshot(
                    scene,
                    self._draft_text(old),
                    "conflict",
                    missing=missing,
                    source_version_id=old.source_version_id,
                )
            return await self._write_draft(scene, old, local, missing=missing), archived
        archived = (
            await self._snapshot(
                scene,
                local,
                "conflict",
                missing=missing,
                source_version_id=old.source_version_id,
            )
            if local.text
            else None
        )
        return old, archived

    async def choose_draft(self, scene_id: UUID, revision: int) -> SceneVersion:
        scene, draft = await self._checked_draft(scene_id, revision)
        if draft is None:
            raise AppError("not_found", 404)
        version = await self._snapshot(
            scene,
            self._draft_text(draft),
            "chosen",
            missing=self._missing(draft),
            source_version_id=draft.source_version_id,
        )
        await self.choose(scene.id, version.id)
        return version

    async def _record_choice(self, version: SceneVersion) -> None:
        if version.origin == "generated" and not version.ever_chosen:
            await self._versions(version.scene_id).update(version.id, ever_chosen=True)

    async def choose(
        self, scene_id: UUID, version_id: UUID | None, *, deleted: bool = False
    ) -> Scene:
        await self.store.lock()
        repo = self.store.trash if deleted else self.store.live
        await repo.get(scene_id)
        if self.format == "screenplay":
            await SceneAdaptations(self.store.session, self.store.project).choose(
                scene_id, version_id
            )
            return await repo.get(scene_id)
        if version_id is not None:
            await self._record_choice(await self._versions(scene_id).get(version_id))
        return await repo.update(
            scene_id, chosen_version_id=version_id, updated_at=utc_now()
        )

    async def choice_state(
        self, scene_id: UUID, *, deleted: bool = False
    ) -> tuple[bool, bool]:
        scene = await (self.store.trash if deleted else self.store.live).get(scene_id)
        chosen_id = scene.chosen_version_id
        if self.format == "screenplay":
            adaptation = await SceneAdaptations(
                self.store.session, self.store.project
            ).get(scene_id)
            chosen_id = adaptation.chosen_version_id if adaptation else None
        if chosen_id is None:
            return False, False
        version = await self._versions(scene_id).get(chosen_id)
        draft = await self._draft(scene_id)
        return draft is not None and bool(draft.text) and draft.text != version.content[
            "text"
        ], version.stop is not None

    async def add_generated(
        self,
        scene_id: UUID,
        run_id: UUID,
        text: VersionText,
        manifest: SceneManifest,
        *,
        parent_ids: list[UUID],
        flavour: Flavour | None = None,
        title: SceneTitle | None = None,
        stop: Stop | None = None,
        source_version_id: UUID | None = None,
        identifier: UUID | None = None,
    ) -> SceneVersion:
        await self.store.lock(include_deleted=True)
        scene = await self.store.all.get(scene_id, for_update=True)
        run = await project_runs(
            self.store.session, scene.owner_id, scene.project_id
        ).get(run_id, for_update=True)
        if str(scene_id) not in anchored_scene_ids(run.anchor):
            raise AppError("not_found", 404)
        if run.tool == "screenplay_adapt" and (
            self.format != "screenplay" or source_version_id is None
        ):
            raise AppError("not_found", 404)
        if identifier is not None:
            # A retry with the same version id must also respect an intervening erase.
            existing = await self._versions(scene_id, erased=True).list(
                limit=1,
                extra=(SceneVersion.id == identifier, SceneVersion.run_id == run.id),
            )
            if existing:
                return existing[0]
        await self._validate_manifest(scene, run, manifest)
        parents = await self._parents(scene_id, parent_ids)
        # Run completion only appends a version, even when an author is typing.
        return await self._insert_version(
            scene,
            text,
            "generated",
            "generated",
            [row.id for row in parents],
            run=run,
            manifest=manifest,
            flavour=flavour,
            title=title,
            stop=stop,
            source_version_id=source_version_id,
            identifier=identifier,
        )

    async def _validate_manifest(
        self, scene: Scene, run: AssistRun, manifest: SceneManifest
    ) -> None:
        session, project = self.store.session, self.store.project
        # These rows can have been deleted during the call. Their project is
        # still verifiable and their revisions describe the earlier input.
        for model, ids in (
            (OutlineNode, manifest.node_revisions),
            (Entity, manifest.entity_revisions),
            (Scene, manifest.reveal_scene_ids),
            (ProjectRule, manifest.rule_ids),
        ):
            repo = ProjectChildRepository(session, model, project, true())
            for identifier in ids:
                await repo.get(identifier)
        earlier = ProjectChildRepository(
            session, SceneVersion, project, SceneVersion.format == "prose"
        )
        for entry in [*manifest.earlier_text, manifest.next_text]:
            if entry is not None:
                await earlier.get(entry.version_id)
        if manifest.base_version_id is not None:
            await self._versions(scene.id, erased=True).get(manifest.base_version_id)
        if manifest.screenplay_before is not None:
            await ProjectChildRepository(
                session, SceneVersion, project, SceneVersion.format == "screenplay"
            ).get(manifest.screenplay_before.version_id)
        if manifest.approach_item_id is not None:
            await ProjectChildRepository(session, AssistItem, project, true()).get(
                manifest.approach_item_id
            )
        receipt = await OwnedRepository(
            session,
            ModelCall,
            scene.owner_id,
            (ModelCall.project_id == scene.project_id)
            & (ModelCall.action_id == run.action_id),
        ).get(manifest.call_id)
        if run.tool == "screenplay_adapt":
            attempts = run.anchor.get("attempt_scenes")
            if not isinstance(attempts, dict) or attempts.get(
                str(receipt.attempt)
            ) != str(scene.id):
                raise AppError("not_found", 404)

    async def import_version(
        self,
        scene: Scene,
        identifier: UUID,
        text: VersionText,
        origin: Origin,
        saved_as: SavedAs,
        parent_ids: list[UUID],
        *,
        flavour: Flavour | None = None,
        title: SceneTitle | None = None,
        stop: Stop | None = None,
        note: SceneNote | None = None,
        created_at: datetime | None = None,
        ever_chosen: bool = False,
        source_version_id: UUID | None = None,
        import_id: UUID | None = None,
        version_number: int | None = None,
    ) -> SceneVersion:
        # The bundle importer scopes preallocated parent ids to this scene.
        return await self._insert_version(
            scene,
            text,
            origin,
            saved_as,
            parent_ids,
            identifier=identifier,
            flavour=flavour,
            title=title,
            stop=stop,
            note=note,
            created_at=created_at,
            ever_chosen=ever_chosen,
            source_version_id=source_version_id,
            import_id=import_id,
            version_number=version_number,
        )

    async def import_draft(
        self,
        scene: Scene,
        data: DraftText,
        *,
        missing: MissingDraftParents,
        source_version_id: UUID | None = None,
    ) -> SceneDraft:
        return await self._write_draft(
            scene, None, data, missing=missing, source_version_id=source_version_id
        )

    async def import_erased_sources(self, sources: list[tuple[Scene, UUID]]) -> None:
        assert self.format == "prose"
        now = utc_now()
        await ProjectChildRepository(
            self.store.session,
            SceneVersion,
            self.store.project,
            SceneVersion.format == self.format,
        ).create_many(
            [
                {
                    "id": identifier,
                    "scene_id": scene.id,
                    "format": self.format,
                    "origin": "author",
                    "saved_as": "kept",
                    "parent_ids": [],
                    "content": {},
                    "manifest": {},
                    "char_count": 0,
                    "erased_at": now,
                }
                for scene, identifier in sources
            ]
        )
        await self.store.all.update_many(
            (scene.id for scene, _ in sources if scene.status == "idea"),
            status="draft",
            updated_at=now,
        )

    async def choose_imported_texts(self, rows: list[dict[str, object]]) -> None:
        assert self.format == "prose"
        records = await self._manuscripts().create_many(
            rows, options=(load_only(SceneVersion.id, SceneVersion.scene_id),)
        )
        for start in range(0, len(records), 200):
            chosen = {
                row.scene_id: literal(row.id, Uuid)
                for row in records[start : start + 200]
            }
            await self.store.all.update_many(
                chosen,
                chosen_version_id=case(chosen, value=Scene.id),
            )

    def _manuscripts(self) -> ProjectChildRepository[SceneVersion]:
        return ProjectChildRepository(
            self.store.session,
            SceneVersion,
            self.store.project,
            (SceneVersion.format == "prose") & SceneVersion.import_id.is_not(None),
        )

    async def manuscript_records(
        self, import_id: UUID | None = None
    ) -> list[SceneVersion]:
        return await self._manuscripts().list(
            limit=None,
            extra=() if import_id is None else (SceneVersion.import_id == import_id,),
            options=(defer(SceneVersion.content, raiseload=True),),
        )

    async def scenes_with_other_writing(self, records: list[SceneVersion]) -> set[UUID]:
        imported = {record.scene_id: record.id for record in records}
        blocked: set[UUID] = set()
        for start in range(0, len(records), 200):
            ids = [record.scene_id for record in records[start : start + 200]]
            versions = await ProjectChildRepository(
                self.store.session, SceneVersion, self.store.project, true()
            ).list(
                limit=None,
                extra=(SceneVersion.scene_id.in_(ids),),
                options=(defer(SceneVersion.content, raiseload=True),),
            )
            drafts = await ProjectChildRepository(
                self.store.session, SceneDraft, self.store.project, true()
            ).list(
                limit=None,
                extra=(SceneDraft.scene_id.in_(ids),),
                options=(defer(SceneDraft.text, raiseload=True),),
            )
            adaptations = await ProjectChildRepository(
                self.store.session, SceneAdaptation, self.store.project, true()
            ).list(limit=None, extra=(SceneAdaptation.scene_id.in_(ids),))
            blocked.update(
                row.scene_id for row in versions if imported[row.scene_id] != row.id
            )
            blocked.update(row.scene_id for row in drafts)
            blocked.update(row.scene_id for row in adaptations)
        return blocked

    async def set_note(
        self,
        scene_id: UUID,
        version_id: UUID,
        note: SceneNote | None,
        *,
        expected_note: str | None,
    ) -> SceneVersion:
        await self.store.lock()
        await self.store.live.get(scene_id)
        version = await self._versions(scene_id).get(version_id, for_update=True)
        if version.note == note:
            return version
        if version.note != expected_note:
            raise AppError("scenes.note_conflict", 409)
        return await self._versions(scene_id).update(version_id, note=note)

    async def _wipe(self, scene_id: UUID, version_id: UUID) -> None:
        if self.format == "prose":
            await erase_version_findings(
                self.store.session, self.store.project, version_id
            )
        await self._versions(scene_id).update(
            version_id,
            content={},
            manifest={},
            note=None,
            title=None,
            text_hash=None,
            erased_at=utc_now(),
        )

    async def erase_version(self, scene_id: UUID, version_id: UUID) -> None:
        await self.store.lock()
        scene = await self.store.all.get(scene_id, for_update=True)
        await self._versions(scene_id).get(version_id)
        adaptation = await SceneAdaptations(self.store.session, self.store.project).get(
            scene_id
        )
        if version_id == scene.chosen_version_id or (
            adaptation is not None and version_id == adaptation.chosen_version_id
        ):
            raise AppError("scenes.version_chosen", 409)
        await self._wipe(scene_id, version_id)

    async def erase_deleted_scene(
        self, scene_id: UUID, *, payers: Payers, revision: int | None = None
    ) -> None:
        """Erase the scene's writing in every format, keeping its bookkeeping."""
        await self.store.lock()
        scene = await self.store.trash.get(scene_id, for_update=True)
        if revision is not None:
            check_revision(scene.revision, revision)
        await OutputLayouts(self.store.session, self.store.project).erase_act_records(
            scene_id
        )
        brief = SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
        brief = brief.model_copy(update={"notes": "", "reveals": ""})
        await self.store.trash.update(
            scene_id,
            chosen_version_id=None,
            brief=brief.model_dump(mode="json"),
            revision=scene.revision + 1,
            updated_at=utc_now(),
        )
        members = ProjectChildRepository(
            self.store.session, SceneCast, self.store.project, true()
        )
        for member in await members.list(
            limit=None, extra=(SceneCast.scene_id == scene_id,)
        ):
            await members.update(member.id, note=None)
        adaptations = SceneAdaptations(self.store.session, self.store.project)
        adaptation = await adaptations.get(scene_id)
        if adaptation is not None:
            await adaptations.rows.update(
                adaptation.id, chosen_version_id=None, checked_version_id=None
            )
        for format in VERSION_FORMATS:
            versions = SceneVersions(self.store, format)
            for version in await versions._versions(scene_id).list(limit=None):
                await versions._wipe(scene_id, version.id)
            drafts = versions._drafts(scene_id)
            for draft in await drafts.list(limit=None):
                # A pre-erasure revision must remain stale after restoration.
                await drafts.update(
                    draft.id,
                    text="",
                    text_hash=hash_text(""),
                    parent_ids=[],
                    source_version_id=None,
                    missing_parent_count=0,
                    missing_model_parent=False,
                    revision=draft.revision + 1,
                    updated_at=utc_now(),
                )
        repo = project_runs(self.store.session, scene.owner_id, scene.project_id)
        for run in await repo.list(
            limit=None,
            extra=(run_scene_filter(scene_id),),
        ):
            run = await repo.get(run.id, for_update=True)
            if run.tool == "screenplay_adapt":
                erased = run.anchor.get("erased_scene_ids")
                await repo.update(
                    run.id,
                    anchor={
                        **run.anchor,
                        "erased_scene_ids": list(
                            dict.fromkeys(
                                [
                                    *(erased if isinstance(erased, list) else []),
                                    str(scene_id),
                                ]
                            )
                        ),
                    },
                )
                items = run_items(self.store.session, run)
                for item in await items.list(
                    limit=None,
                    extra=(
                        AssistItem.content["scene_id"].as_string() == str(scene_id),
                    ),
                ):
                    await items.update(
                        item.id, content={}, note=None, verification=None
                    )
                continue
            if run.status in {"queued", "running"}:
                await complete(repo, run, "interrupted", payers=payers)
            await erase(repo, run)
