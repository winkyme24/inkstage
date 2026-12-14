from asyncio import gather
from random import Random
from uuid import UUID

import pytest
from sqlalchemy import true
from sqlalchemy.exc import IntegrityError

from app.ai.metering import actions, calls, usage
from app.core.errors import AppError
from app.core.ownership import OwnedRepository
from app.db.models import Credential, SceneCast, SceneDraft, SceneNode, SceneVersion
from app.db.session import make_session_factory
from app.services.assist.runs import project_runs, run_items
from app.services.bundle_data import (
    MAX_BUNDLE_BYTES,
    BundleDraft,
    BundleScene,
    BundleSceneVersion,
)
from app.services.bundle_export import export_project
from app.services.bundle_import import import_project, parse_bundle
from app.services.projects import ProjectChildRepository, project_writer
from app.services.scene_data import (
    CastEntry,
    DraftText,
    SceneBrief,
    SceneManifest,
    ScenePlan,
    VersionText,
    Writing,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from tests.isolation.test_adoption import item_path, make_node
from tests.isolation.test_adoption_undo import (
    adopt_at,
    assert_refused,
    detail_url,
    post_adoption,
    undo,
)
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_enrich_cast import run_tool as run_figure
from tests.isolation.test_isolation import create_project
from tests.test_identities import download as ticketed_download
from tests.test_identities import login


def writer(app, configured):
    return project_writer(app.state.write_session_factory, configured[0], configured[1])


async def start_run(session, project, scene):
    action = await actions(session, project.owner_id).create(
        project_id=project.id, type="scene_write", status="running"
    )
    credential = (
        await OwnedRepository(session, Credential, project.owner_id, true()).list()
    )[0]
    call = await calls(session, project.owner_id).create(
        action_id=action.id,
        project_id=project.id,
        attempt=1,
        provider="openai",
        model="fake",
        credential_id=credential.id,
        streamed=True,
        status="ok",
        latency_ms=1,
        usage_reported=True,
        usage_complete=True,
    )
    await usage(session, project.owner_id).create(
        call_id=call.id,
        unit="token_out",
        quantity=20,
        cost_nusd=200,
    )
    run = await project_runs(session, project.owner_id, project.id).create(
        project_id=project.id,
        tool="scene_write",
        status="running",
        anchor={"scene_id": str(scene.id)},
        input={"direction": "Invented direction"},
        manifest={},
        options={},
        action_id=action.id,
    )
    await run_items(session, run).create(
        project_id=project.id,
        run_id=run.id,
        position=1,
        kind="proposal",
        content={"text": "Invented approach"},
        note="Invented note",
    )
    manifest = SceneManifest(
        scene_revision=scene.revision,
        context_size="standard",
        provider="openai",
        model="fake",
        call_id=call.id,
    )
    return run, manifest


async def generated(session, project, scene, *, text, stop=None):
    run, manifest = await start_run(session, project, scene)
    version = await SceneVersions(SceneStore(session, project)).add_generated(
        scene.id, run.id, VersionText(text=text), manifest, parent_ids=[], stop=stop
    )
    return version, run, manifest


async def test_draft_revisions_save_moments_and_choice(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Test"))
        versions = SceneVersions(store)
        draft = await versions.save_draft(scene.id, 0, DraftText(text="First"))
        assert draft.revision == 1
        assert (await store.live.get(scene.id)).status == "draft"
        base = await versions.snapshot_draft(scene.id, 1, "base")
        assert (base.origin, base.saved_as) == ("author", "base")
        kept = await versions.snapshot_draft(scene.id, 1, "kept")
        assert kept.id == base.id
        await versions.choose_draft(scene.id, 1)
        assert await versions.choice_state(scene.id) == (False, False)
        await versions.save_draft(scene.id, 1, DraftText(text="Polished"))
        assert await versions.choice_state(scene.id) == (True, False)
        for stale in (
            lambda: versions.save_draft(scene.id, 1, DraftText(text="Stale")),
            lambda: versions.snapshot_draft(scene.id, 1, "kept"),
            lambda: versions.snapshot_draft(scene.id, 1, "base"),
            lambda: versions.choose_draft(scene.id, 1),
            lambda: versions.replace_draft(scene.id, 1, from_version=base.id),
            lambda: versions.resolve_conflict(
                scene.id, 1, DraftText(text="Stale"), keep_mine=False
            ),
        ):
            with pytest.raises(AppError) as raised:
                await stale()
            assert raised.value.code == "revision_conflict"
            assert raised.value.params == {"current_revision": 2}
        await versions.replace_draft(scene.id, 2, from_version=base.id)
        assert await versions.choice_state(scene.id) == (False, False)
        saved = {v.saved_as: v for v in await versions.history(scene.id)}
        assert saved["before_replace"].content["text"] == "Polished"
        partial, _, _ = await generated(
            session, project, scene, text="Cut off", stop="max_tokens"
        )
        await versions.choose(scene.id, partial.id)
        assert await versions.choice_state(scene.id) == (True, True)
        draft = await versions.replace_draft(scene.id, 3, from_version=partial.id)
        selected = await versions.choose_draft(scene.id, draft.revision)
        assert (selected.origin, selected.saved_as, selected.stop) == (
            "edited",
            "chosen",
            None,
        )
        assert await versions.choice_state(scene.id) == (False, False)
        await store.set_budget(scene.id, 100)
        assert (await store.live.get(scene.id)).revision == 1


async def test_draft_slots_are_unique_per_format(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        rows = ProjectChildRepository(session, SceneDraft, project, true())
        values = {"scene_id": scene.id, "text": "", "text_hash": "", "parent_ids": []}
        await rows.create(format="screenplay", **values)
        assert await versions.get_draft(scene.id) is None
        prose = await versions.save_draft(scene.id, 0, DraftText(text="Invented prose"))
        assert prose.format == "prose"
        assert (await versions.get_draft(scene.id)).id == prose.id
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await rows.create(format="prose", **values)


@pytest.mark.parametrize("keep_mine", [True, False])
async def test_two_windows_and_run_completion_keep_both_texts(
    app, configured, keep_mine
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Two windows"))
        await SceneVersions(store).save_draft(
            scene.id, 0, DraftText(text="Shared start")
        )
        run, manifest = await start_run(session, project, scene)

    async def window(text):
        try:
            async with writer(app, configured) as (session, project):
                return await SceneVersions(SceneStore(session, project)).save_draft(
                    scene.id, 1, DraftText(text=text)
                )
        except AppError as exc:
            assert exc.code == "revision_conflict"
            return text

    answers = await gather(window("Window one"), window("Window two"))
    [loser] = [answer for answer in answers if isinstance(answer, str)]
    [winner] = [answer.text for answer in answers if not isinstance(answer, str)]
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        await versions.add_generated(
            scene.id, run.id, VersionText(text="Run finished"), manifest, parent_ids=[]
        )
        draft = await versions.get_draft(scene.id)
        assert (draft.text, draft.revision) == (winner, 2)
        settled, archived = await versions.resolve_conflict(
            scene.id, 2, DraftText(text=loser), keep_mine=keep_mine
        )
        assert settled.text == (loser if keep_mine else winner)
        [snapshot] = [
            row
            for row in await versions.history(scene.id)
            if row.saved_as == "conflict"
        ]
        assert snapshot.content["text"] == (winner if keep_mine else loser)
        assert archived is not None and archived.id == snapshot.id


@pytest.mark.parametrize("moment", ["base", "before_replace", "chosen", "conflict"])
async def test_other_draft_saving_moments_preserve_generated_text(
    app, configured, moment
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        result, _, _ = await generated(session, project, scene, text="Invented output")
        await versions.replace_draft(scene.id, 0, from_version=result.id)
        # An autosave with no additional parents keeps existing provenance.
        draft = await versions.save_draft(
            scene.id, 1, DraftText(text="Invented output")
        )
        assert draft.parent_ids == [str(result.id)]
        if moment == "base":
            await versions.snapshot_draft(scene.id, 2, "base")
        elif moment == "before_replace":
            await versions.replace_draft(scene.id, 2, mixed=DraftText(text="New draft"))
        elif moment == "chosen":
            await versions.choose_draft(scene.id, 2)
        else:
            await versions.resolve_conflict(
                scene.id, 2, DraftText(text="Second window"), keep_mine=True
            )
        await versions.choose(scene.id, None)
        [saved] = [
            row for row in await versions.history(scene.id) if row.saved_as == moment
        ]
        assert saved.origin == "edited"
        assert saved.id != result.id


async def test_mixed_draft_tracks_both_parents(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Test"))
        await versions.save_draft(scene.id, 0, DraftText(text="Written text"))
        mine = await versions.snapshot_draft(scene.id, 1, "kept")
        result, _, _ = await generated(session, project, scene, text="Generated text")
        draft = await versions.replace_draft(
            scene.id,
            1,
            mixed=DraftText(text="Combined text", parent_ids=[mine.id, result.id]),
        )
        saved = await versions.snapshot_draft(scene.id, draft.revision, "kept")
        assert saved.origin == "mixed"
        assert saved.parent_ids == [str(mine.id), str(result.id)]


async def test_erasure_keeps_bookkeeping_and_blocks_late_result(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(
            ScenePlan(
                title="Test", brief=SceneBrief(notes="Scene note", reveals="Scene line")
            )
        )
        await versions.save_draft(scene.id, 0, DraftText(text="Before erasure"))
        first = await versions.snapshot_draft(scene.id, 1, "kept")
        await versions.erase_version(scene.id, first.id)
        _, run, manifest = await generated(session, project, scene, text="Output")
        [output] = await versions.history(scene.id)
        await versions.replace_draft(scene.id, 1, from_version=output.id)
        history = {row.saved_as: row for row in await versions.history(scene.id)}
        assert history["before_replace"].content["text"] == "Before erasure"
        assert history["before_replace"].id != first.id
        await versions.choose(scene.id, output.id)
        with pytest.raises(AppError, match="scenes.version_chosen"):
            await versions.erase_version(scene.id, output.id)
        await store.delete(scene.id, 1)
        after_delete = await versions.add_generated(
            scene.id,
            run.id,
            VersionText(text="Completed while deleted"),
            manifest,
            parent_ids=[],
        )
        await versions.erase_version(scene.id, after_delete.id)
        await versions.erase_deleted_scene(scene.id, payers={})
        await store.restore(scene.id)
        assert not await versions.history(scene.id)
        with pytest.raises(AppError, match="not_found"):
            await versions.get_version(scene.id, output.id)
        assert (await versions.get_draft(scene.id)).text == ""
        assert (await store.live.get(scene.id)).brief["notes"] == ""
        with pytest.raises(AppError, match="not_found"):
            await versions.add_generated(
                scene.id, run.id, VersionText(text="Late"), manifest, parent_ids=[]
            )
        rows = ProjectChildRepository(session, SceneVersion, project, true())
        erased = await rows.get(output.id)
        assert (
            erased.content,
            erased.manifest,
            erased.title,
            erased.note,
            erased.text_hash,
        ) == (
            {},
            {},
            None,
            None,
            None,
        )
        assert erased.call_id == manifest.call_id
        [cost] = await usage(session, project.owner_id).list()
        assert cost.cost_nusd == 200
        erased_run = await project_runs(
            session, project.owner_id, project.id, include_erased=True
        ).get(run.id)
        assert erased_run.anchor == {"scene_id": str(scene.id)}
        assert erased_run.input == {}
        [item] = await run_items(session, erased_run).list()
        assert (item.content, item.note) == ({}, None)


async def test_random_draft_operations_match_model(app, configured):
    rng = Random(48)
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(ScenePlan(title="Model"))
        text = "Start"
        revision = 1
        kept = set()
        chosen = None
        await versions.save_draft(scene.id, 0, DraftText(text=text))
        for _ in range(55):
            operation = rng.choice(
                ("save", "replace", "keep", "choose", "mine", "other", "base")
            )
            new = str(rng.randrange(8))
            if operation == "save":
                await versions.save_draft(scene.id, revision, DraftText(text=new))
                text, revision = new, revision + 1
            elif operation == "replace":
                kept.add(text)
                await versions.replace_draft(
                    scene.id, revision, mixed=DraftText(text=new)
                )
                text, revision = new, revision + 1
            elif operation in {"keep", "base"}:
                kept.add(text)
                await versions.snapshot_draft(
                    scene.id, revision, "kept" if operation == "keep" else "base"
                )
            elif operation == "choose":
                kept.add(text)
                chosen = text
                await versions.choose_draft(scene.id, revision)
            else:
                keep_mine = operation == "mine"
                kept.add(text if keep_mine else new)
                await versions.resolve_conflict(
                    scene.id, revision, DraftText(text=new), keep_mine=keep_mine
                )
                if keep_mine:
                    text, revision = new, revision + 1
            draft = await versions.get_draft(scene.id)
            assert (draft.text, draft.revision) == (text, revision)
            assert {
                row.content["text"] for row in await versions.history(scene.id)
            } == kept
            assert await versions.choice_state(scene.id) == (
                chosen is not None and chosen != text,
                False,
            )


async def test_small_bundle_preserves_kept_generated_text(
    app, client, configured, caplog
):
    caplog.set_level("DEBUG")
    owner, project_id, _, _ = configured
    node = UUID(await make_node(client, project_id, "Outline"))
    entity_collection = f"/api/projects/{project_id}/entities"
    actor = UUID(
        (
            await client.post(
                entity_collection, json={"kind": "character", "name": "Actor"}
            )
        ).json()["id"]
    )
    place = UUID(
        (
            await client.post(
                entity_collection, json={"kind": "place", "name": "Place"}
            )
        ).json()["id"]
    )
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        await store.save_writing(Writing(style_notes="Invented style"))
        scene = await store.create(
            ScenePlan(
                title="Test",
                outline_node_ids=[node],
                place_id=place,
                cast=[CastEntry(character_id=actor)],
                brief=SceneBrief(
                    reveals="Invented line", pov_id=actor, extra_card_ids=[place]
                ),
            )
        )
        await store.move(scene.id, 1, place=True)
        result, _, _ = await generated(
            session, project, scene, text="Kept generated text"
        )
        draft = await versions.replace_draft(scene.id, 0, from_version=result.id)
        kept = await versions.snapshot_draft(scene.id, draft.revision, "kept")
        assert kept.id != result.id
        assert kept.origin == "edited"
        assert kept.parent_ids == [str(result.id)]
        chosen, _, _ = await generated(session, project, scene, text="Chosen output")
        await versions.choose(scene.id, chosen.id)
        await versions.replace_draft(scene.id, 1, from_version=chosen.id)
        deleted = await store.create(ScenePlan(title="Deleted with draft"))
        await versions.save_draft(deleted.id, 0, DraftText(text="Soft-deleted text"))
        await store.delete(deleted.id, 1)
        full = await export_project(
            session,
            owner,
            project_id,
            scope="project",
            node_id=None,
            entity_ids=[],
            history=False,
        )
        assert len(full.bundle.scenes[0].versions) == 3

    reply = await ticketed_download(
        client,
        f"/api/projects/{project_id}/export",
        {"format": "bundle", "omit_unchosen_generated": "true"},
    )
    assert reply.status_code == 200
    bundle = parse_bundle(reply.content)
    assert bundle.format_version == 3
    assert bundle.omitted_generated_versions == 1
    assert b'"manifest"' not in reply.content
    assert b'"run_id"' not in reply.content
    async with app.state.write_session_factory.begin() as session:
        imported = await import_project(session, owner, bundle, name=None)
        assert imported.counts["scene_versions"] == 2
        assert imported.counts["scene_drafts"] == 2
        assert [item.target for item in imported.dropped_references] == [result.id]
    async with project_writer(
        app.state.write_session_factory, owner, imported.project_id
    ) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        [copied] = await store.list_scenes()
        assert copied.id != scene.id
        assert copied.narrative_pos is not None
        assert copied.place_id != place
        assert copied.brief["pov_id"] != str(actor)
        assert copied.brief["reveals"] == "Invented line"
        assert project.writing["style_notes"] == "Invented style"
        [linked] = await store.outline_node_ids(copied.id)
        assert linked != node
        history = {row.saved_as: row for row in await versions.history(copied.id)}
        assert history["kept"].content["text"] == "Kept generated text"
        assert copied.chosen_version_id == history["generated"].id
        assert (await versions.get_draft(copied.id)).text == "Chosen output"
        [trash] = await store.list_scenes(deleted=True)
        await store.restore(trash.id)
        assert (await versions.get_draft(trash.id)).text == "Soft-deleted text"
    assert "Kept generated text" not in caplog.text
    assert "Soft-deleted text" not in caplog.text


def test_bundle_limit_fits_six_versions_and_a_draft_for_370_scenes():
    from uuid import uuid4

    sample = "雨" * 3_000
    scene = BundleScene(
        id=uuid4(),
        title="Example",
        versions=[
            BundleSceneVersion(
                id=uuid4(), text=sample, origin="author", saved_as="kept"
            )
            for _ in range(6)
        ],
        draft=BundleDraft(text=sample),
    )
    measured = (len(scene.model_dump_json().encode("utf-8")) + 1) * 370
    assert 20 * 1024 * 1024 < measured < MAX_BUNDLE_BYTES


async def test_settings_save_does_not_replace_writing(app, client, configured):
    settings_url = f"/api/projects/{configured[1]}/settings"
    original = (await client.get(settings_url)).json()
    async with writer(app, configured) as (session, project):
        await SceneStore(session, project).save_writing(
            Writing(style_notes="Keep this")
        )
    assert (await client.put(settings_url, json=original)).status_code == 200
    async with writer(app, configured) as (session, project):
        assert project.writing["style_notes"] == "Keep this"
        with pytest.raises(AppError, match="revision_conflict"):
            await SceneStore(session, project).save_writing(
                Writing(style_notes="Stale")
            )


async def test_scene_references_survive_adoption_and_undo(app, client, configured):
    _, project_id, _, _ = configured
    existing = await make_node(client, project_id, "Existing open gap", state="open")
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create_from_node(UUID(existing))
    result = await adopt_at(
        client,
        configured,
        existing,
        [
            {
                "title": "Proposed parent",
                "children": [{"title": "Proposed child"}],
            }
        ],
    )
    parent = result["nodes"][0]
    child = parent["children"][0]["id"]
    assert parent["parent_id"] is None
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        assert await store.outline_node_ids(scene.id) == [UUID(existing)]
        linked = await store.create_from_node(UUID(child))
        await SceneVersions(store).save_draft(
            linked.id, 0, DraftText(text="Scene linked to proposed child")
        )
    endpoint = detail_url(project_id, result)
    await assert_refused(
        client,
        endpoint,
        {"id": parent["id"], "kind": "node", "reason": "has_children"},
        {"id": child, "kind": "node", "reason": "referenced"},
    )
    assert (await undo(client, endpoint, keep=True))["removed_node_ids"] == []
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        assert await store.outline_node_ids(linked.id) == [UUID(child)]
        assert (
            await SceneVersions(store).get_draft(linked.id)
        ).text == "Scene linked to proposed child"


@pytest.mark.parametrize("reference", ["cast", "pov", "extra"])
async def test_scene_card_reference_keeps_adopted_card(
    app, client, configured, reference
):
    project_id = configured[1]
    left = await make_node(client, project_id, "Left")
    right = await make_node(client, project_id, "Right")
    path, run = await run_figure(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third")],
        {"after_id": left, "before_id": right},
    )
    option = run["items"][1]
    adopted = await post_adoption(
        client,
        item_path(path, option),
        cards=option["content"]["cards"],
        nodes=[{"title": "Created node"}],
    )
    [card] = adopted["entity_ids"]
    identifier = UUID(card)
    async with writer(app, configured) as (session, project):
        await SceneStore(session, project).create(
            ScenePlan(
                title="Test",
                cast=[CastEntry(character_id=identifier)]
                if reference == "cast"
                else [],
                brief=SceneBrief(
                    pov_id=identifier if reference == "pov" else None,
                    extra_card_ids=[identifier] if reference == "extra" else [],
                ),
            )
        )
    await assert_refused(
        client,
        detail_url(project_id, adopted),
        {"id": card, "kind": "card", "reason": "referenced"},
    )


async def test_scene_rows_are_owner_and_project_scoped(
    app, client, configured, account_factory
):
    owner, project_id, _, _ = configured
    actor = UUID(
        (
            await client.post(
                f"/api/projects/{project_id}/entities",
                json={"kind": "character", "name": "Actor"},
            )
        ).json()["id"]
    )
    node = UUID(await make_node(client, project_id, "Outline"))
    another_project = await create_project(client)
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        scene = await store.create(
            ScenePlan(
                title="Test",
                outline_node_ids=[node],
                cast=[CastEntry(character_id=actor)],
            )
        )
        draft = await versions.save_draft(scene.id, 0, DraftText(text="Invented"))
        version = await versions.choose_draft(scene.id, 1)
        [member] = await ProjectChildRepository(
            session, SceneCast, project, true()
        ).list()
        [link] = await ProjectChildRepository(
            session, SceneNode, project, true()
        ).list()
        other_scene = await store.create(ScenePlan(title="Another"))
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await store.live.update(other_scene.id, chosen_version_id=version.id)
        with pytest.raises(AppError, match="not_found"):
            await versions.get_version(other_scene.id, version.id)

    other = await account_factory()
    await login(client, other.email)
    other_project = await create_project(client)
    for owner_id, identifier in ((owner, another_project), (other.id, other_project)):
        async with project_writer(
            app.state.write_session_factory, owner_id, identifier
        ) as (session, project):
            store = SceneStore(session, project)
            with pytest.raises(AppError, match="not_found"):
                await SceneVersions(store).get_draft(scene.id)
            for model, row in (
                (SceneCast, member),
                (SceneNode, link),
                (SceneDraft, draft),
                (SceneVersion, version),
            ):
                repo = ProjectChildRepository(session, model, project, true())
                with pytest.raises(AppError, match="not_found"):
                    await repo.get(row.id)
                assert not await repo.list()


async def test_restore_retains_reading_order_through_renumbering(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        first, removed, last = [
            await store.import_scene(ScenePlan(title=name), position, None, None)
            for position, name in enumerate(("First", "Removed", "Last"), 1)
        ]
        await store.delete(removed.id, removed.revision)
        added = await store.create(
            ScenePlan(title="Inserted"), place=True, before_id=last.id
        )
        restored = await store.restore(removed.id)
        assert [row.id for row in await store.list_scenes()] == [
            first.id,
            restored.id,
            added.id,
            last.id,
        ]
        assert first.revision == last.revision == added.revision == 1


async def test_deleted_outline_link_does_not_delete_the_scene(app, client, configured):
    project_id = configured[1]
    identifier = await make_node(client, project_id, "Outline")
    node_url = f"/api/projects/{project_id}/outline/nodes/{identifier}"
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create_from_node(UUID(identifier))
        await SceneVersions(store).save_draft(
            scene.id, 0, DraftText(text="Preserve this")
        )
    assert (await client.delete(node_url, params={"revision": 1})).status_code == 204
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        plan = await store.plan(scene.id)
        assert not plan.outline_node_ids
        await store.update_plan(
            scene.id, 1, plan.model_copy(update={"title": "New title"})
        )
        [link] = await ProjectChildRepository(
            session, SceneNode, project, true()
        ).list()
        assert link.node_id == UUID(identifier)
        assert (await SceneVersions(store).get_draft(scene.id)).text == "Preserve this"
    assert (await client.post(f"{node_url}/restore")).status_code == 200
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        assert await store.outline_node_ids(scene.id) == [UUID(identifier)]
        assert await store.scene_ids(UUID(identifier)) == [scene.id]


@pytest.mark.usefixtures("core_migration_db")
async def test_scene_migration_round_trip_with_data(app, configured, settings, engine):
    from asyncio import to_thread

    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.core.config import SERVER_DIR

    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Test"))
        versions = SceneVersions(store)
        await versions.save_draft(scene.id, 0, DraftText(text="Invented text"))
        await versions.choose_draft(scene.id, 1)
    config = Config(str(SERVER_DIR / "alembic.ini"))
    revision = ScriptDirectory.from_config(config).get_revision("0015")
    assert revision is not None and isinstance(revision.down_revision, str)
    with pytest.MonkeyPatch.context() as env:
        env.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
        env.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
        await to_thread(command.downgrade, config, revision.down_revision)
        await to_thread(command.upgrade, config, "head")
    async with project_writer(
        make_session_factory(engine, immediate=True),
        configured[0],
        configured[1],
    ) as (session, project):
        assert not await SceneStore(session, project).list_scenes()
        assert project.writing == {}
