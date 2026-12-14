from asyncio import to_thread
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import true

from app.core.config import SERVER_DIR
from app.core.errors import AppError
from app.db.models import ManuscriptReceipt, OutputLayout, SceneAdaptation, SceneVersion
from app.services import output_layouts
from app.services.bundle_data import BundleLayout
from app.services.bundle_import import import_project, parse_bundle
from app.services.output_data import (
    ActRecord,
    LayoutMark,
    MarkChange,
    NovelLayoutSettings,
    ReadingScene,
    ScreenplayLayoutSettings,
)
from app.services.output_grouping import revise_grouping
from app.services.output_layouts import OutputLayouts
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)
from app.services.scene_adaptations import SceneAdaptations
from app.services.scene_assembly import assemble_scenes
from app.services.scene_data import DraftText, ScenePlan, VersionText
from app.services.scene_versions import MissingDraftParents, SceneVersions
from app.services.scenes import SceneStore
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scene_retention import bundle_for
from tests.isolation.test_scenes import writer


async def test_layout_save_batches_independent_omissions(app, configured, monkeypatch):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        placed = []
        for number in range(42):
            scene = await store.import_scene(
                ScenePlan(title=f"Sample {number}"), number + 1, None, None
            )
            placed.append(ReadingScene(scene.id, scene.title))
        unplaced = await store.create(ScenePlan(title="Unplaced sample"))
        omitted = [scene.id for scene in placed[1:-1]] + [unplaced.id]
        expected_marks: dict[UUID, LayoutMark] = {}
        expected_records: dict[UUID, ActRecord] = {}
        for identifier in omitted:
            assert not revise_grouping(
                "novel",
                identifier,
                placed,
                placed,
                expected_marks,
                expected_records,
                act="leave_out",
            )

        def unexpected_regrouping(*_args, **_kwargs):
            pytest.fail("Independent omissions should not regroup the whole book")

        layouts = OutputLayouts(session, project)
        settings = NovelLayoutSettings()
        with monkeypatch.context() as patch:
            patch.setattr(output_layouts, "revise_grouping", unexpected_regrouping)
            layout, notices = await layouts.save(
                "novel",
                settings,
                [
                    LayoutMark(scene_id=identifier, left_out=True)
                    for identifier in omitted
                ],
                0,
            )
        assert layout.marks == list(expected_marks.values())
        assert notices == []
        [row] = await layouts.rows.list()
        assert [ActRecord.model_validate(item) for item in row.act_records] == list(
            expected_records.values()
        )

        restored = placed[-2].id
        layout, notices = await layouts.save(
            "novel",
            settings,
            [mark for mark in layout.marks if mark.scene_id != restored],
            layout.revision,
        )
        assert [(note.code, note.scene_id) for note in notices] == [
            ("marks_restored", restored)
        ]
        assert {mark.scene_id for mark in layout.marks} == set(omitted) - {restored}


async def test_layout_and_adaptation_resolve_only_project_scenes(
    app, configured, account_factory
):
    other = await account_factory()
    async with app.state.write_session_factory.begin() as session:
        project = await project_repository(session, other.id).create(
            name="Other project", writing_language="en"
        )
        hidden = await SceneStore(session, project).create(
            ScenePlan(title="Other scene")
        )
        hidden_version = await SceneVersions(
            SceneStore(session, project), "screenplay"
        ).import_version(
            hidden,
            uuid4(),
            VersionText(text="Invented other script"),
            "author",
            "kept",
            [],
        )
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Own scene"))
        layouts = OutputLayouts(session, project)
        with pytest.raises(AppError, match="validation_failed"):
            await layouts.save(
                "novel", NovelLayoutSettings(), [LayoutMark(scene_id=hidden.id)], 0
            )
        with pytest.raises(AppError, match="not_found"):
            await SceneAdaptations(session, project).choose(scene.id, hidden_version.id)
        with pytest.raises(AppError, match="not_found"):
            await SceneAdaptations(session, project).get(hidden.id)
        # Simulate a dangling mark without pointing at another owner's scene.
        missing = uuid4()
        await ProjectChildRepository(session, OutputLayout, project, true()).create(
            form="novel",
            settings=NovelLayoutSettings().model_dump(mode="json"),
            marks=[
                LayoutMark(scene_id=missing, start="chapter").model_dump(mode="json")
            ],
        )
        assert not (await layouts.get("novel")).marks
        exported = await bundle_for(session, project)
        assert not exported.layouts[0].marks
        assert [drop.target for drop in exported.dropped_references] == [missing]


def test_output_models_add_no_adoption_undo_references():
    for model in (OutputLayout, SceneAdaptation):
        targets = {
            key.referred_table.name for key in model.__table__.foreign_key_constraints
        }
        assert targets <= {"projects", "users", "scenes", "scene_versions"}


@pytest.mark.parametrize("erased_source", [False, True])
async def test_bundle_v3_keeps_layouts_formats_and_source(
    app, configured, erased_source
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        layouts = OutputLayouts(session, project)
        prose = SceneVersions(store)
        screenplay = SceneVersions(store, "screenplay")
        scene = await store.create(ScenePlan(title="Example scene"), place=True)
        source = await prose.import_version(
            scene,
            uuid4(),
            VersionText(text="Invented source"),
            "generated",
            "generated",
            [],
        )
        receipt = await ProjectChildRepository(
            session, ManuscriptReceipt, project, true()
        ).create(data={})
        imported = await prose._insert_version(
            scene,
            VersionText(text="Invented chapter"),
            "imported",
            "imported",
            [],
            import_id=receipt.id,
        )
        await prose.choose(scene.id, imported.id)
        await prose.save_draft(scene.id, 0, DraftText(text="Prose working text"))
        chosen = await screenplay.import_version(
            scene,
            uuid4(),
            VersionText(text="Invented screenplay"),
            "generated",
            "generated",
            [],
            source_version_id=source.id,
        )
        omitted = await screenplay.import_version(
            scene,
            uuid4(),
            VersionText(text="Unchosen screenplay"),
            "generated",
            "generated",
            [],
        )
        adaptations = SceneAdaptations(session, project)
        for invalid, pointer in (
            (chosen.id, prose.choose),
            (imported.id, screenplay.choose),
            (chosen.id, adaptations.check),
        ):
            with pytest.raises(AppError, match="not_found"):
                await pointer(scene.id, invalid)
        await screenplay.choose(scene.id, chosen.id)
        await adaptations.check(scene.id, source.id)
        await screenplay.import_draft(
            scene,
            DraftText(text="Screenplay working text", parent_ids=[chosen.id]),
            source_version_id=source.id,
            missing=MissingDraftParents(),
        )
        assert await prose.choice_state(scene.id) == (True, False)
        assert await screenplay.choice_state(scene.id) == (True, False)
        assembly = await assemble_scenes(store, format="screenplay", include_text=True)
        assert assembly.scenes[0].text == "Invented screenplay"
        with pytest.raises(AppError, match="scenes.version_chosen"):
            await screenplay.erase_version(scene.id, chosen.id)
        defaults = (await layouts.get("screenplay")).settings
        assert isinstance(defaults, ScreenplayLayoutSettings)
        assert defaults.episode_word == "集"
        assert defaults.screenplay_kind == "series"
        assert defaults.allow_voice_over is False
        assert defaults.scene_numbering == "continuous"
        novel_defaults = (await layouts.get("novel")).settings
        assert isinstance(novel_defaults, NovelLayoutSettings)
        assert novel_defaults.chapter_word == "章"
        screenplay_settings = ScreenplayLayoutSettings(
            episode_word="集",
            screenplay_kind="short_series",
            allow_voice_over=True,
            scene_numbering="per_episode",
            note="Invented front matter",
            adaptation_notes="Invented adaptation notes",
        )
        for form in ("novel", "screenplay"):
            await layouts.save(
                form,
                screenplay_settings
                if form == "screenplay"
                else NovelLayoutSettings(note="Invented layout note"),
                [
                    LayoutMark(
                        scene_id=scene.id,
                        start="volume",
                        title="Opening",
                        volume_heading="Volume heading",
                    )
                ],
                0,
            )
        if erased_source:
            await prose.erase_version(scene.id, source.id)
        complete = await bundle_for(session, project)
        assert any(row.id == omitted.id for row in complete.scenes[0].versions)
        assert (
            next(row.settings for row in complete.layouts if row.form == "screenplay")
            == screenplay_settings
        )
        complete_import = await import_project(
            session,
            project.owner_id,
            parse_bundle(complete.model_dump_json().encode()),
            name="Full copy",
        )
        assert complete_import.counts["scene_versions"] == (3 if erased_source else 4)
        assert complete_import.counts["scene_drafts"] == 2
        small = await bundle_for(session, project, small=True)
        assert small.format_version == 3 and small.omitted_generated_versions == 1
        assert {row.id for row in small.scenes[0].versions} == (
            {imported.id, chosen.id}
            if erased_source
            else {imported.id, chosen.id, source.id}
        )
        assert bool(small.dropped_references) is erased_source
        assert b"import_id" not in small.model_dump_json().encode()
        # A layout reference outside the bundle is dropped and reported on import.
        missing = uuid4()
        small.layouts[0].marks.append(LayoutMark(scene_id=missing, start="chapter"))
        result = await import_project(
            session,
            project.owner_id,
            parse_bundle(small.model_dump_json().encode()),
            name=None,
        )
        assert result.counts["scene_adaptations"] == 1
        assert result.counts["output_layouts"] == 2
        assert missing in {drop.target for drop in result.dropped_references}

    async with project_writer(
        app.state.write_session_factory, configured[0], result.project_id
    ) as (session, project):
        store = SceneStore(session, project)
        [scene] = await store.list_scenes()
        prose = SceneVersions(store)
        screenplay = SceneVersions(store, "screenplay")
        assert (await prose.get_draft(scene.id)).text == "Prose working text"
        [chosen] = await screenplay.history(scene.id)
        draft = await screenplay.get_draft(scene.id)
        adaptation = await SceneAdaptations(session, project).get(scene.id)
        assert (
            chosen.source_version_id
            == draft.source_version_id
            == adaptation.checked_version_id
        )
        assert adaptation.chosen_version_id == chosen.id
        assert chosen.id != small.scenes[0].adaptation.chosen_version_id
        fetched_source = await ProjectChildRepository(
            session, SceneVersion, project, SceneVersion.format == "prose"
        ).get(chosen.source_version_id)
        assert (fetched_source.erased_at is not None) is erased_source
        assert (
            await prose.get_version(scene.id, scene.chosen_version_id)
        ).origin == "imported"
        assert (
            await prose.get_version(scene.id, scene.chosen_version_id)
        ).import_id is None
        novel = await OutputLayouts(session, project).get("novel")
        restored_screenplay = await OutputLayouts(session, project).get("screenplay")
        assert restored_screenplay.settings == screenplay_settings
        assert [mark.scene_id for mark in novel.marks] == [scene.id]
        assert novel.marks[0].volume_heading == "Volume heading"
        assert (await bundle_for(session, project)).scenes[0].erased_source_ids == (
            [fetched_source.id] if erased_source else []
        )
        await store.delete(scene.id, scene.revision)
        await prose.erase_deleted_scene(scene.id, payers={}, revision=scene.revision)
        assert not await prose.history(scene.id, deleted=True)
        assert not await screenplay.history(scene.id, deleted=True)
        assert not (await prose.get_draft(scene.id, deleted=True)).text
        assert not (await screenplay.get_draft(scene.id, deleted=True)).text
        cleared = await SceneAdaptations(session, project).get(scene.id)
        assert cleared.chosen_version_id is cleared.checked_version_id is None


async def test_replacing_screenplay_draft_can_clear_its_source(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Example scene"))
        prose = SceneVersions(store, "prose")
        await prose.save_draft(scene.id, 0, DraftText(text="Invented prose"))
        source = await prose.snapshot_draft(scene.id, 1, "kept")
        screenplay = SceneVersions(store, "screenplay")
        adapted = await screenplay.import_version(
            scene,
            uuid4(),
            VersionText(text="Adapted text"),
            "generated",
            "generated",
            [],
            source_version_id=source.id,
        )
        hand_written = await screenplay.import_version(
            scene,
            uuid4(),
            VersionText(text="Hand-written text"),
            "author",
            "kept",
            [],
        )
        draft = await screenplay.replace_draft(scene.id, 0, from_version=adapted.id)
        assert draft.source_version_id == source.id
        edited = await screenplay.save_draft(
            scene.id, draft.revision, DraftText(text="Edited adaptation")
        )
        assert edited.source_version_id == source.id
        replaced = await screenplay.replace_draft(
            scene.id, edited.revision, from_version=hand_written.id
        )
        assert replaced.source_version_id is None
        assert (
            await screenplay.choose_draft(scene.id, replaced.revision) == hand_written
        )


def test_layout_settings_reject_the_other_form_and_client_act_records():
    for settings_type, field, value in (
        (NovelLayoutSettings, "episode_word", "集"),
        (ScreenplayLayoutSettings, "chapter_word", "章"),
        (ScreenplayLayoutSettings, "imported_front_matter", []),
        (NovelLayoutSettings, "act_records", []),
        (ScreenplayLayoutSettings, "act_records", []),
        (ScreenplayLayoutSettings, "adaptation_notes", "a" * 1001),
    ):
        with pytest.raises(ValidationError, match=field):
            settings_type.model_validate({field: value})


def test_bundle_layout_text_obeys_the_shared_limits():
    heading = "例" * 500
    front_matter = ["字" * 30_000] * 20
    fields = ("heading", "title", "volume_heading", "volume_title")
    mark = {"scene_id": uuid4(), **dict.fromkeys(fields, heading)}
    settings = {
        "form": "novel",
        "title": heading,
        "imported_front_matter": front_matter,
    }
    layout = {"id": uuid4(), "form": "novel", "settings": settings, "marks": [mark]}
    BundleLayout.model_validate(layout)

    for field in fields:
        with pytest.raises(ValidationError, match=field):
            BundleLayout.model_validate(
                layout | {"marks": [mark | {field: heading + "例"}]}
            )
    for field, value in (
        ("title", heading + "例"),
        ("imported_front_matter", [*front_matter, "More"]),
        ("imported_front_matter", ["字" * 30_001]),
    ):
        with pytest.raises(ValidationError, match=field):
            BundleLayout.model_validate(
                layout | {"settings": settings | {field: value}}
            )


@pytest.mark.parametrize("small", [False, True])
async def test_bundle_remaps_act_records_and_skips_missing_ones_without_reporting(
    app, configured, small
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        layouts = OutputLayouts(session, project)
        a, b, c = [
            await store.create(ScenePlan(title=title), place=True)
            for title in ("Sample A", "Sample B", "Sample C")
        ]
        await layouts.save(
            "novel",
            NovelLayoutSettings(),
            [
                LayoutMark(
                    scene_id=a.id, start="volume", volume_heading="Sample volume"
                ),
                LayoutMark(scene_id=b.id, start="continue"),
                LayoutMark(scene_id=c.id, start="continue"),
            ],
            0,
        )
        await store.delete(b.id, b.revision)
        exported = await bundle_for(session, project, small=small)
        [layout] = exported.layouts
        [record] = layout.act_records
        assert record.scene_id == b.id
        assert (record.before.left, record.before.right) == (a.id, c.id)
        assert record.after is None
        assert {change.scene_id for change in record.marks} == {b.id, c.id}
        missing = uuid4()
        layout.act_records.append(
            ActRecord(
                scene_id=missing,
                act="delete",
                before=None,
                after=None,
                marks=[
                    MarkChange(
                        scene_id=missing,
                        before=None,
                        after=LayoutMark(scene_id=missing, start="join"),
                    )
                ],
            )
        )
        result = await import_project(
            session,
            project.owner_id,
            parse_bundle(exported.model_dump_json().encode()),
            name=None,
        )
        assert result.dropped_references == []
        deleted = await store.trash.get(b.id)
        await SceneVersions(store).erase_deleted_scene(
            b.id, payers={}, revision=deleted.revision
        )
        assert (await layouts._rows())["novel"].act_records == []

    async with project_writer(
        app.state.write_session_factory, configured[0], result.project_id
    ) as (session, project):
        store = SceneStore(session, project)
        layouts = OutputLayouts(session, project)
        first, last = await store.list_scenes()
        [deleted] = await store.list_scenes(deleted=True)
        records = layouts._records(
            (await layouts._rows())["novel"], {first.id, deleted.id, last.id}
        )
        assert set(records) == {deleted.id}
        assert records[deleted.id].before.left == first.id
        assert records[deleted.id].before.right == last.id
        await store.restore(deleted.id, revision=deleted.revision)
        assert [change.code for change in store.layout_changes] == ["marks_restored"]
        assert {
            mark.scene_id: mark.start for mark in (await layouts.get("novel")).marks
        } == {
            first.id: "volume",
            deleted.id: "continue",
            last.id: "continue",
        }


@pytest.mark.parametrize("format_version", [1, 2])
async def test_legacy_bundle_still_imports(app, configured, format_version):
    from app.services.bundle_data import Bundle

    async with writer(app, configured) as (session, project):
        payload = {
            "format": "inkstage.bundle",
            "format_version": format_version,
            "project": {"name": "Example", "writing_language": "en"},
        }
        if format_version == 2:
            payload["scenes"] = [
                {
                    "id": str(uuid4()),
                    "title": "Earlier scene",
                    "draft": {"text": "Earlier text"},
                }
            ]
        result = await import_project(
            session, project.owner_id, Bundle.model_validate(payload), name=None
        )
        assert result.counts.get("scene_drafts", 0) == int(format_version == 2)
        assert "output_layouts" not in result.counts


@pytest.mark.usefixtures("core_migration_db")
async def test_output_migration_preserves_existing_scene_choices(
    app, configured, settings
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Existing scene"))
        versions = SceneVersions(store)
        await versions.save_draft(scene.id, 0, DraftText(text="Invented existing text"))
        chosen = await versions.choose_draft(scene.id, 1)
        scene_id, chosen_id = scene.id, chosen.id
    await app.state.session_factory.kw["bind"].dispose()
    config = Config(str(SERVER_DIR / "alembic.ini"))
    with pytest.MonkeyPatch.context() as env:
        env.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
        env.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
        await to_thread(command.downgrade, config, "0015")
        await to_thread(command.upgrade, config, "head")
        await to_thread(command.check, config)
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        assert (await store.live.get(scene_id)).chosen_version_id == chosen_id
        assert (
            await SceneVersions(store).get_draft(scene_id)
        ).text == "Invented existing text"
        assert (
            len(
                await ProjectChildRepository(
                    session, SceneVersion, project, true()
                ).list()
            )
            == 1
        )


@pytest.mark.usefixtures("core_migration_db")
async def test_output_migration_refuses_to_drop_new_layout_data(
    app, configured, settings
):
    async with writer(app, configured) as (session, project):
        await OutputLayouts(session, project).save(
            "novel",
            NovelLayoutSettings(note="Invented note"),
            [],
            0,
        )
    config = Config(str(SERVER_DIR / "alembic.ini"))
    with pytest.MonkeyPatch.context() as env:
        env.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
        env.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
        with pytest.raises(RuntimeError, match="Downgrade would discard"):
            await to_thread(command.downgrade, config, "0015")
    async with writer(app, configured) as (session, project):
        layout = await OutputLayouts(session, project).get("novel")
        assert layout.settings.note == "Invented note"
