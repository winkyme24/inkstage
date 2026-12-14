from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import true

from app.core.errors import AppError
from app.db.models import SceneDraft
from app.services import bundle_data
from app.services.bundle_data import Bundle
from app.services.bundle_export import export_project
from app.services.bundle_import import import_project, parse_bundle
from app.services.projects import ProjectChildRepository, project_writer
from app.services.scene_data import (
    CastEntry,
    DraftText,
    SceneBrief,
    ScenePlan,
    VersionText,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from tests.isolation.test_adoption import make_node
from tests.isolation.test_adoption_undo import adopt_at
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scenes import generated, writer
from tests.test_identities import download


async def bundle_for(session, project, *, small=False):
    return (
        await export_project(
            session,
            project.owner_id,
            project.id,
            scope="project",
            node_id=None,
            entity_ids=[],
            history=False,
            omit_unchosen_generated=small,
        )
    ).bundle


@pytest.mark.parametrize("erased", [False, True])
@pytest.mark.parametrize("mixed", [False, True])
async def test_dropped_parent_preserves_draft_origin(app, configured, erased, mixed):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        model, _, _ = await generated(session, project, scene, text="Model text")
        if mixed:
            await versions.save_draft(scene.id, 0, DraftText(text="Written text"))
            author = await versions.snapshot_draft(scene.id, 1, "kept")
            await versions.replace_draft(
                scene.id,
                1,
                mixed=DraftText(text="Combined text", parent_ids=[model.id, author.id]),
            )
        else:
            await versions.replace_draft(scene.id, 0, from_version=model.id)
        if erased:
            await versions.erase_version(scene.id, model.id)
        bundle = await bundle_for(session, project, small=not erased)
        [record] = bundle.scenes
        assert model.id not in {row.id for row in record.versions}
        assert record.draft.origin == ("mixed" if mixed else "edited")
        imported = await import_project(
            session,
            project.owner_id,
            parse_bundle(bundle.model_dump_json().encode()),
            name="Copy",
        )
    async with project_writer(
        app.state.write_session_factory, configured[0], imported.project_id
    ) as (session, project):
        # A second export no longer has the original missing parent id.
        bundle = await bundle_for(session, project)
        [record] = bundle.scenes
        assert record.draft.origin == ("mixed" if mixed else "edited")
        again = await import_project(
            session,
            project.owner_id,
            parse_bundle(bundle.model_dump_json().encode()),
            name="Second copy",
        )
    async with project_writer(
        app.state.write_session_factory, configured[0], again.project_id
    ) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        [scene] = await store.list_scenes()
        await versions.save_draft(
            scene.id, 1, DraftText(text="Polished imported draft")
        )
        kept = await versions.snapshot_draft(scene.id, 2, "kept")
        assert kept.origin == ("mixed" if mixed else "edited")


async def test_small_bundle_keeps_once_chosen_and_noted_versions(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        noted, _, _ = await generated(session, project, scene, text="Text with note")
        chosen, _, _ = await generated(session, project, scene, text="Past choice")
        await generated(session, project, scene, text="Untouched generation")
        await versions.set_note(scene.id, noted.id, "Invented note", expected_note=None)
        await versions.choose(scene.id, chosen.id)
        await versions.choose(scene.id, None)
        await versions.replace_draft(scene.id, 0, from_version=chosen.id)
        assert (await versions.snapshot_draft(scene.id, 1, "kept")).id == chosen.id
        await versions.replace_draft(scene.id, 1, from_version=noted.id)
        assert (await versions.snapshot_draft(scene.id, 2, "kept")).id != noted.id
        small = await bundle_for(session, project, small=True)
        assert small.omitted_generated_versions == 1
        [record] = small.scenes
        retained = {
            row.text: row for row in record.versions if row.origin == "generated"
        }
        assert retained["Text with note"].note == "Invented note"
        assert retained["Past choice"].ever_chosen is True
        copy = await import_project(
            session,
            project.owner_id,
            parse_bundle(small.model_dump_json().encode()),
            name="Copy",
        )
    async with project_writer(
        app.state.write_session_factory, configured[0], copy.project_id
    ) as (session, project):
        again = await bundle_for(session, project, small=True)
        assert again.omitted_generated_versions == 0
        [record] = again.scenes
        assert any(
            row.ever_chosen and row.text == "Past choice" for row in record.versions
        )


async def test_plan_edits_preserve_cards_in_trash_and_bundle_cast_note(
    app, client, configured
):
    collection = f"/api/projects/{configured[1]}/entities"
    ids = []
    for kind, name in (
        ("place", "Test place"),
        ("character", "Test actor"),
        ("item", "Test item"),
    ):
        response = await client.post(collection, json={"kind": kind, "name": name})
        assert response.status_code == 201, response.text
        ids.append(UUID(response.json()["id"]))
    place, actor, extra = ids
    async with writer(app, configured) as (session, project):
        scene = await SceneStore(session, project).create(
            ScenePlan(
                title="Test",
                place_id=place,
                cast=[CastEntry(character_id=actor, note="Cast note")],
                brief=SceneBrief(
                    pov_id=actor, extra_card_ids=[extra], notes="Scene note"
                ),
            )
        )
    for card_id in ids:
        assert (await client.delete(f"{collection}/{card_id}")).status_code == 204
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        plan = await store.plan(scene.id)
        assert plan.place_id is plan.brief.pov_id is None
        assert plan.brief.extra_card_ids == []
        await store.update_plan(
            scene.id, 1, plan.model_copy(update={"title": "Changed title"})
        )
        exported = await bundle_for(session, project)
        copied = await import_project(session, project.owner_id, exported, name="Copy")
        assert any(
            item.field == "cast.0.character_id" for item in copied.dropped_references
        )
    async with project_writer(
        app.state.write_session_factory, configured[0], copied.project_id
    ) as (session, project):
        store = SceneStore(session, project)
        [copied_scene] = await store.list_scenes()
        assert (
            await store.plan(copied_scene.id)
        ).brief.notes == "Scene note\n\nCast note"
    for card_id in ids:
        assert (await client.post(f"{collection}/{card_id}/restore")).status_code == 200
    async with writer(app, configured) as (session, project):
        plan = await SceneStore(session, project).plan(scene.id)
        assert plan.title == "Changed title"
        assert plan.place_id == place and plan.brief.pov_id == actor
        assert plan.brief.extra_card_ids == [extra]
        assert plan.cast[0].note == "Cast note"


async def test_linked_open_nonleaf_adopts_inside_node(app, client, configured):
    project_id = configured[1]
    parent = await make_node(client, project_id, "Open parent", state="open")
    await make_node(client, project_id, "Current child", parent_id=parent)
    async with writer(app, configured) as (session, project):
        await SceneStore(session, project).create_from_node(UUID(parent))
    adopted = await adopt_at(client, configured, parent, [{"title": "Proposed child"}])
    [created] = adopted["nodes"]
    assert created["parent_id"] == parent


async def test_history_row_cannot_write_immutable_version(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        await versions.save_draft(scene.id, 0, DraftText(text="Kept text"))
        saved = await versions.snapshot_draft(scene.id, 1, "kept")
        version_id, old_hash = saved.id, saved.text_hash
    with pytest.raises(ValueError, match="cannot be changed through ORM rows"):
        async with writer(app, configured) as (session, project):
            [row] = await SceneVersions(SceneStore(session, project)).history(scene.id)
            row.content = {"text": "Unauthorized change"}
    async with writer(app, configured) as (session, project):
        [row] = await SceneVersions(SceneStore(session, project)).history(scene.id)
        assert row.id == version_id
        assert row.content["text"] == "Kept text" and row.text_hash == old_hash


async def test_erase_wipes_drafts_in_every_format(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        await versions.save_draft(scene.id, 0, DraftText(text="Prose"))
        rows = ProjectChildRepository(session, SceneDraft, project, true())
        await rows.create(
            scene_id=scene.id,
            format="screenplay",
            text="Screenplay",
            text_hash="",
            parent_ids=[],
        )
        await store.delete(scene.id, 1)
        await versions.erase_deleted_scene(scene.id, payers={})
        assert {(row.format, row.text, row.revision) for row in await rows.list()} == {
            ("prose", "", 2),
            ("screenplay", "", 2),
        }


async def test_version_cap_is_reported_on_export_and_checked_on_import(
    app, client, configured, monkeypatch
):
    monkeypatch.setattr(bundle_data, "MAX_SCENE_VERSIONS", 1)
    monkeypatch.setattr("app.api.bundles.MAX_SCENE_VERSIONS", 1)
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        for text in ("First draft", "Second draft"):
            scene = await store.create(ScenePlan(title="Test"))
            await versions.save_draft(scene.id, 0, DraftText(text=text))
            await versions.snapshot_draft(scene.id, 1, "kept")
    response = await download(
        client, f"/api/projects/{configured[1]}/export?format=bundle"
    )
    assert response.status_code == 200
    assert "scene_versions" in response.headers["Inkstage-Import-Exceeds"]
    with pytest.raises(AppError):
        parse_bundle(response.content)


def test_v1_bundle_rejects_scene_data_and_prose_limit():
    with pytest.raises(ValidationError, match="requires bundle format version 2"):
        Bundle.model_validate(
            {
                "format": "inkstage.bundle",
                "format_version": 1,
                "project": {"name": "Test", "writing_language": "en"},
                "writing": {},
            }
        )
    with pytest.raises(ValidationError):
        VersionText(text="x" * 30_001)
    with pytest.raises(ValidationError):
        DraftText(text="x" * 30_001)


@pytest.mark.parametrize("keep_mine", [True, False])
async def test_draft_conflict_preserves_existing_model_parents(
    app, configured, keep_mine
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        model, _, _ = await generated(session, project, scene, text="Model text")
        await versions.replace_draft(scene.id, 0, from_version=model.id)
        await versions.save_draft(scene.id, 1, DraftText(text="Server edit"))
        await versions.resolve_conflict(
            scene.id, 2, DraftText(text="Local edit"), keep_mine=keep_mine
        )
        if keep_mine:
            saved = await versions.snapshot_draft(scene.id, 3, "kept")
        else:
            [saved] = [
                row
                for row in await versions.history(scene.id)
                if row.saved_as == "conflict"
            ]
        assert saved.origin == "edited"
        assert saved.parent_ids == [str(model.id)]


async def test_empty_draft_is_not_archived(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        await versions.save_draft(scene.id, 0, DraftText(text=""))
        with pytest.raises(AppError, match="validation_failed"):
            await versions.snapshot_draft(scene.id, 1, "kept")
        await versions.replace_draft(scene.id, 1, mixed=DraftText(text="New draft"))
        assert not await versions.history(scene.id)
        saved, archived = await versions.resolve_conflict(
            scene.id, 2, DraftText(text=""), keep_mine=False
        )
        assert archived is None
        assert (saved.text, saved.revision) == ("New draft", 2)
        assert not await versions.history(scene.id)
