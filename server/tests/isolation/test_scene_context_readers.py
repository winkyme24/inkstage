import json
from collections import Counter
from dataclasses import replace

import pytest
from sqlalchemy import true

from app.core.errors import AppError
from app.db.models import ProjectRule, SceneVersion
from app.services.entities import EntityStore
from app.services.entity_data import EntityContent
from app.services.outline import OutlineStore
from app.services.outline_data import OutlineCreate
from app.services.projects import ProjectChildRepository, project_repository
from app.services.scene_context import read_scene_context
from app.services.scene_context_data import (
    ClosingBlock,
    ContextReference,
    SceneContextRead,
    StandardBlock,
)
from app.services.scene_context_limits import LIMITS
from app.services.scene_data import DraftText, SceneBrief, ScenePlan
from app.services.scene_versions import SceneVersions, save_scene_draft_version
from app.services.scenes import SceneStore
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scenes import writer


async def test_reader_selects_and_orders_blocks_and_sets_cache_boundary(
    app, configured
):
    owner, project_id, *_ = configured
    async with writer(app, configured) as (session, project):
        # The notes limit applies to the selected scene block.
        scene = await SceneStore(session, project).create(
            ScenePlan(title="Crossing", brief=SceneBrief(notes="n" * 4001))
        )
        scene_id = scene.id

    request = SceneContextRead(
        system="Reader instructions",
        blocks=(StandardBlock.NEXT_TEXT, StandardBlock.PROJECT_RULES),
        closing=(ClosingBlock("A passage"), ClosingBlock("Read it", False)),
        cache_prefix_blocks=3,
    )
    async with app.state.session_factory() as session, session.begin():
        result = await read_scene_context(session, owner, project_id, scene_id, request)
        system_cached = await read_scene_context(
            session,
            owner,
            project_id,
            scene_id,
            replace(request, cache_prefix_blocks=0),
        )

    assert [part.number for part in result.blocks] == [0, 7, 1, 9, 10]
    assert [part.content.splitlines()[0] for part in result.blocks] == [
        "Reader instructions",
        "NEXT TEXT",
        "PROJECT",
        "A passage",
        "Read it",
    ]
    assert [part.number for part in result.blocks if part.cache] == [9]
    assert [part.number for part in system_cached.blocks if part.cache] == [0]
    assert [part.block for part in result.preview.common_blocks] == [0, 7, 1, 9]
    assert result.preview.common_characters == sum(
        len(part.content) for part in result.blocks[:-1]
    )
    assert result.preview.per_call_characters == [len("Read it")]
    assert result.manifest.references == {}
    assert result.manifest.style_hash is None and result.manifest.outline_map is None
    assert result.manifest.reveal_scene_ids == [] and result.manifest.earlier_text == []


async def test_protected_closing_block_refuses_without_echoing_any_content(
    app, configured, caplog
):
    owner, project_id, fake, _ = configured
    async with writer(app, configured) as (session, project):
        scene_id = (
            await SceneStore(session, project).create(ScenePlan(title="Crossing"))
        ).id
    private_text = "An invented private passage"
    request = SceneContextRead(
        system="Read the following material.",
        blocks=(),
        context_size="standard",
        closing=(ClosingBlock(private_text * 1900),),
    )
    caplog.set_level("DEBUG")
    async with app.state.session_factory() as session, session.begin():
        with pytest.raises(AppError, match="scenes.context_too_large") as error:
            await read_scene_context(session, owner, project_id, scene_id, request)
        allowed = await read_scene_context(
            session,
            owner,
            project_id,
            scene_id,
            replace(
                request, closing=(ClosingBlock(request.closing[0].content, False),)
            ),
        )
    assert error.value.status == 409
    assert [size["available"] for size in error.value.params["sizes"]] == [False, True]
    assert allowed.blocks[-1].content == request.closing[0].content
    assert private_text not in repr(error.value.params)
    assert private_text not in repr(allowed)
    assert private_text not in caplog.text
    assert fake.request is None


async def test_reader_labels_resolve_and_flag_cut_material(app, configured, caplog):
    owner, project_id, *_ = configured
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        rule = await ProjectChildRepository(
            session, ProjectRule, project, true()
        ).create(text="Invented rule", applies_to=None)
        card = await EntityStore.from_project(session, project, locked=True).create(
            EntityContent(
                kind="character",
                name="Traveler",
                data={
                    "persona": {"background": "b" * 1900, "goals": "g" * 1900},
                    "true_self": {
                        "motive": "Invented hidden motive",
                        "hides": "h" * 1900,
                    },
                },
            )
        )
        node = await OutlineStore(session, project, locked=True).create(
            OutlineCreate(title="Invented outline point")
        )
        far = await store.create(ScenePlan(title="Farther"), place=True)
        near = await store.create(ScenePlan(title="Nearer"), place=True)
        scene = await store.create(
            ScenePlan(
                title="Target",
                brief=SceneBrief(pov_id=card.id, reveals="Invented reveal"),
                outline_node_ids=[node.id],
            ),
            place=True,
        )
        following = await store.create(ScenePlan(title="Following"), place=True)
        expected = {
            "P": ContextReference(kind="scene", id=scene.id, revision=scene.revision),
            "R1": ContextReference(kind="rule", id=rule.id, revision=None),
            "C1": ContextReference(kind="card", id=card.id, revision=card.revision),
            "N1": ContextReference(
                kind="node", id=node.id, revision=node.effective_revision
            ),
            "N2": ContextReference(
                kind="node", id=node.id, revision=node.effective_revision
            ),
        }
        for row, text, label in (
            (far, "A distant paragraph.", "E2"),
            (near, "q" * 8200 + "\nThe last paragraph.", "E1"),
            (following, "The next paragraph.", "X"),
        ):
            await versions.save_draft(row.id, 0, DraftText(text=text))
            version = await versions.choose_draft(row.id, 1)
            expected[label] = ContextReference(
                kind="version", id=version.id, revision=version.version_number
            )
        scene_id, picked_id = scene.id, near.id

    request = SceneContextRead(
        "Read the material.",
        (
            StandardBlock.SCENE,
            StandardBlock.CAST,
            StandardBlock.SURROUNDINGS,
            StandardBlock.OUTLINE,
            StandardBlock.PROJECT_RULES,
            StandardBlock.EARLIER_TEXT,
            StandardBlock.NEXT_TEXT,
        ),
        earlier_scene_ids=(picked_id,),
        reference_labels=True,
    )
    caplog.set_level("DEBUG")
    async with app.state.session_factory() as session, session.begin():
        context = await read_scene_context(
            session, owner, project_id, scene_id, request
        )
        assert context == await read_scene_context(
            session, owner, project_id, scene_id, request
        )
        unlabelled = await read_scene_context(
            session,
            owner,
            project_id,
            scene_id,
            replace(request, reference_labels=False),
        )
        versions = ProjectChildRepository(
            session,
            SceneVersion,
            await project_repository(session, owner).get(project_id),
            true(),
        )
        for label in ("E1", "E2", "X"):
            reference = context.manifest.references[label]
            assert (
                await versions.get(reference.id)
            ).version_number == reference.revision

    scene_part, cast, surroundings, outline, rules, earlier, next_part = (
        part.content for part in context.blocks[1:]
    )
    plan_entry = json.loads(scene_part.splitlines()[1])
    (card_entry,) = json.loads(cast.splitlines()[1])
    (node_entry,) = json.loads(surroundings.splitlines()[1])
    outline_entry = json.loads(outline.splitlines()[1])
    (rule_entry,) = json.loads(rules.splitlines()[3])
    near_entry, pick_entry = json.loads(earlier.splitlines()[1])
    next_entry = json.loads(next_part.splitlines()[1])
    labels = [
        entry["label"]
        for entry in (
            plan_entry,
            card_entry,
            node_entry,
            rule_entry,
            near_entry,
            pick_entry,
            next_entry,
        )
    ] + [outline_entry["nodes"][0][outline_entry["fields"].index("label")]]
    assert Counter(labels) == Counter(expected.keys())
    assert context.manifest.references == expected
    assert near_entry["label"] == "E2" and not near_entry["picked"]
    assert pick_entry["label"] == "E1" and pick_entry["picked"]
    assert (
        pick_entry["shortened"] is True and pick_entry["text"] == "The last paragraph."
    )
    assert card_entry["shortened"] is True
    assert unlabelled.manifest.references == {}
    assert '"shortened":true' in next(
        part.content for part in unlabelled.blocks if part.number == StandardBlock.CAST
    )
    assert card_entry["data"]["true_self"]["motive"] == "Invented hidden motive"
    assert "Invented hidden motive" not in "\n".join(
        part.content for part in context.blocks if part.number != StandardBlock.CAST
    )
    for text in (
        "Invented rule",
        "Invented hidden motive",
        "Invented reveal",
        "The last paragraph.",
    ):
        assert text not in context.manifest.model_dump_json()
        assert text not in caplog.text


async def test_reader_applies_core_cut_order_to_reordered_blocks(
    app, configured, monkeypatch
):
    owner, project_id, *_ = configured
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        outline = OutlineStore(session, project, locked=True)
        upstream = await outline.create(OutlineCreate(title="Before", body="o" * 1000))
        own = await outline.create(OutlineCreate(title="Here", body="p" * 1000))
        card = await EntityStore.from_project(session, project, locked=True).create(
            EntityContent(
                kind="lore",
                name="Lantern",
                provenance="invented",
                data={"content": "c" * 1000},
            )
        )
        prior = await store.create(ScenePlan(title="Earlier"), place=True)
        await versions.save_draft(prior.id, 0, DraftText(text="b" * 1000))
        await versions.choose_draft(prior.id, 1)
        scene_id = (
            await store.create(
                ScenePlan(
                    title="Crossing",
                    brief=SceneBrief(extra_card_ids=[card.id]),
                    outline_node_ids=[own.id],
                ),
                place=True,
            )
        ).id
    request = SceneContextRead(
        "Read.",
        (
            StandardBlock.SURROUNDINGS,
            StandardBlock.CAST,
            StandardBlock.OUTLINE,
            StandardBlock.EARLIER_TEXT,
        ),
        context_size="standard",
    )
    async with app.state.session_factory() as session, session.begin():
        base = await read_scene_context(session, owner, project_id, scene_id, request)
        limits = LIMITS["standard"]
        monkeypatch.setitem(
            LIMITS, "standard", replace(limits, total=base.preview.common_characters)
        )
        baseline_sizes = {part.number: len(part.content) for part in base.blocks}
        shrink = 1
        kinds = set()
        for number, kind in (
            (StandardBlock.EARLIER_TEXT, "earlier_text"),
            (StandardBlock.OUTLINE, "outline"),
            (StandardBlock.CAST, "cast"),
            (StandardBlock.SURROUNDINGS, "surroundings"),
        ):
            result = await read_scene_context(
                session,
                owner,
                project_id,
                scene_id,
                replace(request, closing=(ClosingBlock("i" * shrink),)),
            )
            kinds.add(kind)
            assert {cut.kind for cut in result.preview.cut_details} == kinds
            assert result.preview.common_characters <= base.preview.common_characters
            shrink += baseline_sizes[number]
        assert result.manifest.node_revisions == {own.id: own.effective_revision}
        assert upstream.id in result.preview.cut_details[-1].ids


async def test_reader_and_draft_snapshot_use_owner_scope(
    app, configured, account_factory
):
    owner, project_id, *_ = configured
    other = await account_factory()
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene_id = (await store.create(ScenePlan(title="Crossing"))).id
        version_store = SceneVersions(store)
        draft = await version_store.save_draft(
            scene_id, 0, DraftText(text="The cart rolled.")
        )
        first = await save_scene_draft_version(store, scene_id, draft.revision)
        second = await save_scene_draft_version(store, scene_id, draft.revision)
        assert first.id == second.id
        assert first.saved_as == "base"
        assert len(await version_store.history(scene_id)) == 1
        with pytest.raises(AppError, match="revision_conflict"):
            await save_scene_draft_version(store, scene_id, draft.revision + 1)
        edited = await version_store.save_draft(
            scene_id, draft.revision, DraftText(text="The cart stopped.")
        )
        changed = await save_scene_draft_version(store, scene_id, edited.revision)
        assert changed.id != first.id and changed.content["text"] == edited.text
    async with app.state.write_session_factory.begin() as session:
        other_project = await project_repository(session, other.id).create(
            name="Other project", writing_language="en"
        )
        other_project_id = other_project.id
        other_store = SceneStore(session, other_project)
        other_scene_id = (await other_store.create(ScenePlan(title="Other scene"))).id
        with pytest.raises(AppError, match="not_found"):
            await save_scene_draft_version(other_store, scene_id, 1)
    async with app.state.session_factory() as session, session.begin():
        request = SceneContextRead("Read.", (StandardBlock.SCENE,))
        for supplied_owner, supplied_project, supplied_scene in (
            (other.id, project_id, scene_id),
            (other.id, other_project_id, scene_id),
            (owner, project_id, other_scene_id),
        ):
            with pytest.raises(AppError, match="not_found") as error:
                await read_scene_context(
                    session, supplied_owner, supplied_project, supplied_scene, request
                )
            assert error.value.status == 404
