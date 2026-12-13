"""Exercise outline operations through their public routes and count SQL calls."""

import os
from contextlib import contextmanager
from time import perf_counter
from uuid import uuid4

import pytest
from sqlalchemy import event, true

from app.core.errors import AppError
from app.db.models import OutlineNode
from app.services.outline_order import POSITION_GAP
from app.services.projects import ProjectChildRepository, project_repository

from .test_adoption import item_path, outline_url, proposal
from .test_adoption_undo import detail_url
from .test_arrange import ordering, piece, run_arrange
from .test_assist import configured as configured
from .test_bundles import IMPORT, empty_bundle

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
    "import": 18,
}


@contextmanager
def count_statements(engine):
    statements = []

    def capture(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)


@pytest.mark.parametrize(
    "size",
    [
        240,
        pytest.param(2000, marks=PERFORMANCE_SIZES),
        pytest.param(5000, marks=PERFORMANCE_SIZES),
    ],
)
async def test_outline_statement_budget(app, client, configured, size):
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
    engine = app.state.session_factory.kw["bind"]
    async with engine.begin() as connection:
        await connection.execute(
            OutlineNode.__table__.insert(),
            [dict(row, owner_id=owner, project_id=project) for row in records],
        )

    async def measure(label, method, url, *, status=200, **kwargs):
        with count_statements(engine) as statements:
            started = perf_counter()
            reply = await client.request(method, url, **kwargs)
            elapsed = perf_counter() - started
        assert reply.status_code == status, reply.text
        count = len(statements)
        print(f"{size} {label}: {elapsed:.3f}s, {count} SQL executions", flush=True)
        assert 0 < count <= SQL_BUDGET[label], (label, count)
        return reply

    await measure("list", "GET", outline)
    await measure(
        "delete", "DELETE", f"{outline}/{parts[0]}", status=204, params={"revision": 1}
    )
    restored = await measure("restore", "POST", f"{outline}/{parts[0]}/restore")
    assert len(restored.json()["children"]) == 190
    assert all(node["revision"] == 2 for node in restored.json()["children"])
    moved = await measure(
        "move",
        "POST",
        f"{outline}/{parts[0]}/move",
        json={"revision": 2, "parent_id": str(parts[1])},
    )
    assert moved.json()["parent_id"] == str(parts[1])
    path, items = await proposal(client, configured, {"node_id": str(parts[2])})
    adopt = await measure(
        "adopt",
        "POST",
        item_path(path, items[1]),
        status=201,
        json={"nodes": [{"title": f"Proposed scene {index}"} for index in range(190)]},
    )
    undone = await measure(
        "undo",
        "POST",
        f"{detail_url(project, adopt.json())}/undo",
        json={"keep_edited": False},
    )
    assert len(undone.json()["removed_node_ids"]) == 190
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
    imported = await measure("import", "POST", IMPORT, status=201, json=bundle)
    assert imported.json()["counts"]["outline_nodes"] == size
    if size == 240:
        assert imported.json()["counts"]["entity_revisions"] == 61


async def test_arrange_and_undo_have_a_bounded_statement_count(app, client, configured):
    owner, project, _, _ = configured
    engine = app.state.session_factory.kw["bind"]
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
    async with engine.begin() as connection:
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
    with count_statements(engine) as statements:
        adopted = await client.post(
            item_path(link, run["items"][0]), json={"moves": moves}
        )
    assert adopted.status_code == 201, adopted.text
    assert 0 < len(statements) <= 18
    tree = (await client.get(outline_url(project))).json()["tree"]
    assert [row["id"] for row in tree] == list(
        map(str, [first, *reversed(pieces), last])
    )
    assert tree[0]["revision"] == tree[-1]["revision"] == 1

    with count_statements(engine) as statements:
        undone = await client.post(
            f"{detail_url(project, adopted.json())}/undo", json={"keep_edited": False}
        )
    assert undone.status_code == 200, undone.text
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
