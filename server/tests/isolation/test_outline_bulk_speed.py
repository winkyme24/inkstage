"""Exercise outline operations through their public routes and count SQL calls."""

import os
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, true
from sqlalchemy.engine import Engine

from app.core.errors import AppError
from app.db.models import (
    OutlineNode,
    Scene,
    SceneAdaptation,
    SceneCast,
    SceneNode,
    SceneVersion,
)
from app.services.outline_order import POSITION_GAP
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)
from app.services.scene_data import ScenePlan
from app.services.scenes import SceneStore

from .test_adoption import item_path, outline_url, proposal
from .test_adoption_undo import detail_url
from .test_arrange import ordering, piece, run_arrange
from .test_assist import configured as configured
from .test_bundles import IMPORT, download, empty_bundle

PERFORMANCE_SIZES = pytest.mark.skipif(
    not os.getenv("INKSTAGE_OUTLINE_BENCHMARK"), reason="opt-in timing"
)
SQL_BUDGET = {
    "list": 6,
    "delete": 12,
    "restore": 14,
    "move": 12,
    "adopt": 22,
    "undo": 20,
    # Version 3 reserves four statements for layouts, one for adaptations,
    # and two for erased sources and their scene status updates.
    "import": 25,
}


@contextmanager
def count_statements(app):
    engines = {
        app.state.session_factory.kw["bind"].sync_engine,
        app.state.write_session_factory.kw["bind"].sync_engine,
    }
    statements = []

    def capture(conn, _cursor, statement, _params, _context, _executemany):
        if conn.engine in engines and not statement.startswith(
            ("PRAGMA busy_timeout=", "PRAGMA query_only=")
        ):
            statements.append(statement)

    # Both session engines can inherit listeners from the same underlying engine.
    event.listen(Engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


@pytest.mark.parametrize(
    ("size", "scene_links"),
    [
        (240, False),
        pytest.param(240, True, id="scene-links"),
        pytest.param(2000, False, marks=PERFORMANCE_SIZES),
        pytest.param(5000, False, marks=PERFORMANCE_SIZES),
    ],
)
async def test_outline_statement_budget(app, client, configured, size, scene_links):
    owner, project, _, _ = configured
    parts = [uuid4() for _ in range(10)]
    outline = outline_url(project)
    records = [
        {
            "id": part,
            "parent_id": None,
            "position": (index + 1) * POSITION_GAP,
            "title": f"Sample part {index + 1}",
            "entity_ids": [],
        }
        for index, part in enumerate(parts)
    ]
    for index in range(size - len(parts)):
        part = 0 if index < 190 else 1 + (index - 190) % 9
        order = index if part == 0 else (index - 190) // 9
        records.append(
            {
                "id": uuid4(),
                "parent_id": parts[part],
                "position": (order + 1) * POSITION_GAP,
                "title": f"Invented scene {index + 1}",
                "entity_ids": [],
            }
        )
    anchor = records[200]["id"] if scene_links else parts[2]
    anchor_parent = records[200]["parent_id"] if scene_links else anchor
    if scene_links:
        for record in records:
            record["state"] = "open" if record["id"] == anchor else "rough"
    writer = app.state.write_session_factory
    async with writer.begin() as session:
        connection = await session.connection()
        await connection.execute(
            OutlineNode.__table__.insert(),
            [dict(row, owner_id=owner, project_id=project) for row in records],
        )

    linked_nodes = {parts[0], anchor, *(row["id"] for row in records[10:200])}
    if scene_links:
        async with project_writer(writer, owner, project) as (session, row):
            store = SceneStore(session, row)
            scene = await store.create(ScenePlan(title="Linked scene"))
            scene_id = scene.id
            await ProjectChildRepository(session, SceneNode, row, true()).create_many(
                [{"scene_id": scene_id, "node_id": node} for node in linked_nodes]
            )

    async def measure(label, method, url, *, status=200, **kwargs):
        with count_statements(app) as statements:
            started = perf_counter()
            reply = await client.request(method, url, **kwargs)
            elapsed = perf_counter() - started
        assert reply.status_code == status, reply.text
        count = len(statements)
        if method != "GET":
            assert any(
                sql.lstrip().startswith(("INSERT", "UPDATE", "DELETE"))
                for sql in statements
            )
        print(f"{size} {label}: {elapsed:.3f}s, {count} SQL executions", flush=True)
        assert 0 < count <= SQL_BUDGET[label], (label, count)
        return reply

    await measure("list", "GET", outline)
    await measure(
        "delete", "DELETE", f"{outline}/{parts[0]}", status=204, params={"revision": 1}
    )
    if scene_links:
        async with project_writer(writer, owner, project) as (session, row):
            assert await SceneStore(session, row).outline_node_ids(scene_id) == [anchor]
    restored = await measure("restore", "POST", f"{outline}/{parts[0]}/restore")
    assert len(restored.json()["children"]) == 190
    assert all(node["revision"] == 2 for node in restored.json()["children"])
    if scene_links:
        assert restored.json()["scene_ids"] == [str(scene_id)]
        assert all(
            node["scene_ids"] == [str(scene_id)] for node in restored.json()["children"]
        )
    if scene_links:
        async with project_writer(writer, owner, project) as (session, row):
            assert (
                set(await SceneStore(session, row).outline_node_ids(scene_id))
                == linked_nodes
            )
    moved = await measure(
        "move",
        "POST",
        f"{outline}/{parts[0]}/move",
        json={"revision": 2, "parent_id": str(parts[1])},
    )
    assert moved.json()["parent_id"] == str(parts[1])
    path, items = await proposal(client, configured, {"node_id": str(anchor)})
    adopt = await measure(
        "adopt",
        "POST",
        item_path(path, items[1]),
        status=201,
        json={"nodes": [{"title": f"Proposed scene {index}"} for index in range(190)]},
    )
    created = adopt.json()["nodes"]
    assert [node["title"] for node in created] == [
        f"Proposed scene {index}" for index in range(190)
    ]
    created_times = [datetime.fromisoformat(node["created_at"]) for node in created]
    assert created_times == sorted(set(created_times))
    protected = set()
    if scene_links:
        assert all(item["parent_id"] == str(anchor_parent) for item in created)
        protected = {item["id"] for item in created[:95]}
        async with project_writer(writer, owner, project) as (session, row):
            links = ProjectChildRepository(session, SceneNode, row, true())
            await links.create_many(
                [{"scene_id": scene_id, "node_id": UUID(node)} for node in protected]
            )
    undone = await measure(
        "undo",
        "POST",
        f"{detail_url(project, adopt.json())}/undo",
        json={"keep_edited": scene_links},
    )
    removed = set(undone.json()["removed_node_ids"])
    assert removed == {node["id"] for node in created} - protected
    if scene_links:
        refreshed = await client.get(path)
        assert refreshed.status_code == 200, refreshed.text
        assert [item["id"] for item in refreshed.json()["items"]] == [
            item["id"] for item in items
        ]
        async with project_writer(writer, owner, project) as (session, row):
            visible = await SceneStore(session, row).outline_node_ids(scene_id)
            assert set(visible) == linked_nodes | {UUID(node) for node in protected}
    bundle = empty_bundle()
    bundle["outline_nodes"] = [
        dict(
            row,
            id=str(row["id"]),
            parent_id=str(parent) if (parent := row["parent_id"]) else None,
        )
        for row in records
    ]
    if size == 240:
        # Exercise the append-only revision ledger and forward card references
        # under the same import budget as the outline.
        faction = str(uuid4())
        bundle["entities"] = [
            {
                "id": str(uuid4()),
                "name": f"Sample character {index}",
                "kind": "character",
                "data": {"relations": [{"entity_id": faction, "label": "Member"}]},
            }
            for index in range(60)
        ] + [{"id": faction, "name": "Sample guild", "kind": "faction"}]
        bundle["outline_nodes"][0]["entity_ids"] = [faction]
        bundle["ideas"] = [
            {"id": str(uuid4()), "text": f"Sample note {index}"} for index in range(60)
        ]
        bundle["rules"] = [
            {"id": str(uuid4()), "text": f"Sample rule {index}"} for index in range(30)
        ]
    if scene_links:
        bundle["format_version"] = 3
        bundle["scenes"] = [
            {
                "id": str(uuid4()),
                "title": f"Linked scene {index}",
                "created_at": "2025-01-01T00:00:00Z" if index % 2 else None,
                "outline_node_ids": [
                    item["id"] for item in bundle["outline_nodes"][start : start + 12]
                ],
            }
            for index, start in enumerate(range(0, size, 12))
        ]
        missing = str(uuid4())
        bundle["scenes"][0]["outline_node_ids"].append(missing)
        for scene in bundle["scenes"]:
            erased = str(uuid4())
            scene["erased_source_ids"] = [erased]
            scene["adaptation"] = {"checked_version_id": erased}
        bundle["layouts"] = [
            {"id": str(uuid4()), "form": form, "settings": {"form": form}}
            for form in ("screenplay", "novel")
        ]
    imported = await measure("import", "POST", IMPORT, status=201, json=bundle)
    assert imported.json()["counts"]["outline_nodes"] == size
    if size == 240:
        assert imported.json()["counts"]["entity_revisions"] == 61
    if scene_links:
        assert imported.json()["counts"]["scenes"] == len(bundle["scenes"])
        assert imported.json()["counts"]["scene_adaptations"] == len(bundle["scenes"])
        assert imported.json()["counts"]["output_layouts"] == 2
        assert imported.json()["dropped_references"] == [
            {
                "record": bundle["scenes"][0]["id"],
                "field": "outline_node_ids.12",
                "target": missing,
            }
        ]
        copied = imported.json()["project_id"]
        response = await client.get(f"/api/projects/{copied}/export?format=bundle")
        assert response.status_code == 200, response.text
        exported = response.json()
        old_nodes = {row["id"]: row["title"] for row in bundle["outline_nodes"]}
        new_nodes = {row["id"]: row["title"] for row in exported["outline_nodes"]}
        assert old_nodes.keys().isdisjoint(new_nodes)
        assert {
            scene["title"]: {new_nodes[node] for node in scene["outline_node_ids"]}
            for scene in exported["scenes"]
        } == {
            scene["title"]: {
                old_nodes[node] for node in scene["outline_node_ids"] if node != missing
            }
            for scene in bundle["scenes"]
        }


async def test_arrange_and_undo_have_a_bounded_statement_count(app, client, configured):
    owner, project, _, _ = configured
    first, last = uuid4(), uuid4()
    pieces = [uuid4() for _ in range(160)]
    rows = [
        {"id": first, "position": 1, "unplaced_order": None},
        {"id": last, "position": 2, "unplaced_order": None},
        *(
            {"id": identifier, "position": None, "unplaced_order": index * POSITION_GAP}
            for index, identifier in enumerate(pieces, 1)
        ),
    ]
    async with app.state.write_session_factory.begin() as session:
        connection = await session.connection()
        await connection.execute(
            OutlineNode.__table__.insert(),
            [
                dict(
                    row,
                    owner_id=owner,
                    project_id=project,
                    title="Sample piece",
                    entity_ids=[],
                )
                for row in rows
            ],
        )
    moves = [piece(str(identifier), after_id=str(first)) for identifier in pieces]
    link, run = await run_arrange(client, configured, [ordering(moves)])
    assert run["status"] == "succeeded", run
    with count_statements(app) as statements:
        adopted = await client.post(
            item_path(link, run["items"][0]), json={"moves": moves}
        )
    assert adopted.status_code == 201, adopted.text
    assert any(sql.lstrip().startswith("UPDATE") for sql in statements)
    assert 0 < len(statements) <= 18
    tree = (await client.get(outline_url(project))).json()["tree"]
    assert [row["id"] for row in tree] == list(
        map(str, [first, *reversed(pieces), last])
    )
    assert tree[0]["revision"] == tree[-1]["revision"] == 1

    with count_statements(app) as statements:
        undone = await client.post(
            f"{detail_url(project, adopted.json())}/undo", json={"keep_edited": False}
        )
    assert undone.status_code == 200, undone.text
    assert any(sql.lstrip().startswith("UPDATE") for sql in statements)
    assert 0 < len(statements) <= 18
    assert len(undone.json()["unplaced_node_ids"]) == len(pieces)
    restored = (await client.get(outline_url(project))).json()["unplaced"]
    assert [row["id"] for row in restored] == list(map(str, pieces))
    assert all(row["revision"] == 3 for row in restored)


async def test_batch_writes_keep_the_repository_owner_and_project(
    app, configured, account_factory
):
    owner, project_id, _, _ = configured
    foreign_owner = await account_factory()
    writer = app.state.write_session_factory

    async with writer.begin() as session:
        project = await project_repository(session, owner).get(project_id)
        elsewhere = await project_repository(session, owner).create(
            name="Sample elsewhere", writing_language="en"
        )
        foreign = await project_repository(session, foreign_owner.id).create(
            name="Sample separate owner", writing_language="en"
        )
        rows = {"title": "Sample piece", "entity_ids": []}
        repo = ProjectChildRepository(session, OutlineNode, project, true())
        [own] = await repo.create_many(
            [dict(rows, project_id=foreign.id, owner_id=foreign_owner.id)]
        )
        [other] = await ProjectChildRepository(
            session, OutlineNode, elsewhere, true()
        ).create_many([rows])
        [outside] = await ProjectChildRepository(
            session, OutlineNode, foreign, true()
        ).create_many([rows])
        assert (own.owner_id, own.project_id) == (owner, project_id)

    for refused in (other, outside):
        with pytest.raises(AppError) as failure:
            async with writer.begin() as session:
                repo = ProjectChildRepository(session, OutlineNode, project, true())
                await repo.update_many([own.id, refused.id], title="Sample edit")
        assert failure.value.status == 404
    async with writer.begin() as session:
        repo = ProjectChildRepository(session, OutlineNode, project, true())
        assert (await repo.get(own.id)).title == "Sample piece"


@pytest.mark.parametrize("with_dates", [False, True], ids=["undated", "tied-dates"])
async def test_bundle_copy_preserves_record_order_with_a_frozen_clock(
    app, client, configured, monkeypatch, with_dates
):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 2, tzinfo=UTC)

    monkeypatch.setattr("app.db.base.datetime", FrozenClock)
    bundle = empty_bundle()
    bundle["format_version"] = 3
    dates = {"created_at": "2026-01-01T00:00:00Z"} if with_dates else {}

    def row(**values):
        return {"id": str(uuid4()), **dates, **values}

    cards = [row(name=f"Sample card {i}", kind="character") for i in range(5)]
    outline = [row(title=f"Sample beat {i}", position=i + 1) for i in range(3)]
    versions = [
        row(text=f"Sample version {i}", origin="author", saved_as="kept")
        for i in range(4)
    ]
    versions[-1]["parent_ids"] = [versions[0]["id"]]
    versions[1]["format"] = "screenplay"
    versions[1]["source_version_id"] = versions[0]["id"]
    erased = [str(uuid4()), str(uuid4())]
    cast_orders = [cards[::-1], cards[2:] + cards[:2]]
    bundle.update(
        rules=[row(text=f"Sample rule {i}") for i in range(5)],
        ideas=[row(text=f"Sample idea {i}") for i in range(5)],
        entities=cards,
        outline_nodes=outline,
        layouts=[
            row(form=form, settings={"form": form}) for form in ("screenplay", "novel")
        ],
        scenes=[
            row(
                title=f"Sample scene {i}",
                narrative_pos=i + 1,
                cast=[
                    {"character_id": card["id"], "note": card["name"]} for card in order
                ],
                outline_node_ids=[beat["id"] for beat in reversed(outline)],
                versions=versions if i == 0 else [],
                chosen_version_id=versions[-1]["id"] if i == 0 else None,
                erased_source_ids=[erased[i]],
                adaptation={
                    "chosen_version_id": versions[1]["id"] if i == 0 else None,
                    "checked_version_id": erased[i],
                },
            )
            for i, order in enumerate(cast_orders)
        ],
    )

    first_scene, last_scene = bundle["scenes"]
    bundle["layouts"][1]["act_records"] = [
        {
            "scene_id": first_scene["id"],
            "act": "move",
            "before": {"left": last_scene["id"], "right": None},
            "after": {"left": None, "right": last_scene["id"]},
            "marks": [],
        }
    ]

    async def copy(source):
        response = await client.post(IMPORT, json=source)
        assert response.status_code == 201, response.text
        assert response.json()["dropped_references"] == []
        project_id = UUID(response.json()["project_id"])
        async with project_writer(
            app.state.write_session_factory, configured[0], project_id
        ) as (session, project):
            for model in (SceneCast, SceneNode):
                rows = await ProjectChildRepository(
                    session, model, project, true()
                ).list(limit=None)
                timestamps = [record.created_at for record in rows]
                assert timestamps == sorted(set(timestamps))
                assert len(rows) > 1
            scenes = await ProjectChildRepository(session, Scene, project, true()).list(
                limit=None
            )
            assert [scene.title for scene in scenes] == [
                "Sample scene 0",
                "Sample scene 1",
            ]
            adaptations = await ProjectChildRepository(
                session, SceneAdaptation, project, SceneAdaptation.form == "screenplay"
            ).list(limit=None)
            assert [item.scene_id for item in adaptations] == [
                scene.id for scene in scenes
            ]
            sources = await ProjectChildRepository(
                session,
                SceneVersion,
                project,
                (SceneVersion.format == "prose") & SceneVersion.erased_at.is_not(None),
            ).list(limit=None)
            assert [item.id for item in sources] == [
                item.checked_version_id for item in adaptations
            ]
        return (await download(client, project_id)).json()

    first = await copy(bundle)
    second = await copy(first)
    for result in (first, second):
        for group, label in (
            ("rules", "text"),
            ("ideas", "text"),
            ("entities", "name"),
        ):
            rows = result[group]
            assert [record[label] for record in rows] == [
                record[label] for record in bundle[group]
            ]
            times = [datetime.fromisoformat(record["created_at"]) for record in rows]
            if with_dates:
                assert set(times) == {datetime.fromisoformat(dates["created_at"])}
            else:
                assert times == sorted(set(times))

        names = {record["id"]: record["name"] for record in result["entities"]}
        beats = {record["id"]: record["title"] for record in result["outline_nodes"]}
        for index, scene in enumerate(result["scenes"]):
            assert scene["title"] == f"Sample scene {index}"
            assert [names[member["character_id"]] for member in scene["cast"]] == [
                card["name"] for card in cast_orders[index]
            ]
            assert [beats[node_id] for node_id in scene["outline_node_ids"]] == [
                beat["title"] for beat in reversed(outline)
            ]
        history = result["scenes"][0]["versions"]
        assert [layout["form"] for layout in result["layouts"]] == [
            "screenplay",
            "novel",
        ]
        [act] = result["layouts"][1]["act_records"]
        assert act["act"] == "move" and act["marks"] == []
        assert act["scene_id"] == result["scenes"][0]["id"]
        assert (
            act["before"]["left"] == act["after"]["right"] == result["scenes"][1]["id"]
        )
        layout_times = [
            datetime.fromisoformat(layout["created_at"]) for layout in result["layouts"]
        ]
        if with_dates:
            assert set(layout_times) == {datetime.fromisoformat(dates["created_at"])}
        else:
            assert layout_times == sorted(set(layout_times))
        assert [entry["text"] for entry in history] == [
            entry["text"] for entry in versions
        ]
        assert history[-1]["parent_ids"] == [history[0]["id"]]
        assert history[1]["source_version_id"] == history[0]["id"]
        assert result["scenes"][0]["chosen_version_id"] == history[-1]["id"]
