import json
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import true

from app.core.errors import AppError
from app.db.models import Idea, OutlineNode
from app.services.assist.tools import TOOLS, read_prompt
from app.services.outline import OutlineStore
from app.services.projects import ProjectChildRepository, project_writer
from tests.isolation.test_adoption import item_path, make_node, outline_url
from tests.isolation.test_assist import PREFIX, enqueue, terminal
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_outline_assist_tools import sent_surroundings

BODY = "The courier hands over an empty satchel."
PURPOSE = "The sentry notices the missing seal."
REASON = "The courier learns where to look."


def piece(node_id, after_id=None, parent_id=None):
    return dict(node_id=node_id, after_id=after_id, parent_id=parent_id, reason=REASON)


def gap(after_id=None, parent_id=None):
    return dict(
        gap="g1",
        title="Trace the seal",
        purpose="Set up the search",
        after_id=after_id,
        parent_id=parent_id,
    )


def ordering(moves, leftover=(), ideas=()):
    return {
        "kind": "option",
        "content": {
            "title": "Follow the courier",
            "moves": moves,
            "leftover": list(leftover),
            "ideas": list(ideas),
            "holds_because": "Every clue precedes its discovery.",
            "costs": "The courier's role is revealed early.",
        },
    }


async def run_arrange(client, configured, items, **options):
    _, project_id, fake, _ = configured
    fake.response = json.dumps({"items": items})
    run = await enqueue(
        client, project_id, tool="arrange", anchor={}, input={"note": REASON}, **options
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    return path, await terminal(client, path)


def invalid(response, field, code="reference_missing"):
    assert response.status_code == 422, response.text
    assert response.json()["error"]["params"]["errors"] == [
        {"field": field, "type": code}
    ]


def test_prompt_matches_task():
    root = Path(__file__).resolve().parents[3]
    task = (root / "docs/tasks/018-arrange.md").read_text(encoding="utf-8")
    section = task.split("### 4. Prompt", 1)[1]
    body = section.split("\n" + chr(96) * 3 + "\n")[1]
    output = section.split("Output format, appended: " + chr(96), 1)[1].split(
        chr(96), 1
    )[0]
    assert read_prompt("arrange.md") == ("1", f"{body}\n\n{output}")
    assert TOOLS["arrange"].tier == "strong"


async def test_arrange_requires_pieces_and_whole_outline(client, configured):
    _, project_id, fake, _ = configured
    placed = await make_node(client, project_id, "Destination")
    route = PREFIX.format(project_id=project_id)
    invalid(
        await client.post(route, json={"tool": "arrange"}),
        "body.anchor",
        "assist_nothing_to_arrange",
    )
    invalid(
        await client.post(
            route, json={"tool": "arrange", "anchor": {"node_id": placed}}
        ),
        "body.anchor",
        "assist_anchor_shape",
    )
    assert fake.request is None


async def test_arrange_applies_moves_and_preserves_content(client, configured, caplog):
    _, project_id, fake, _ = configured
    caplog.set_level("DEBUG")
    first = await make_node(
        client, project_id, "Courier", body=BODY, purpose=PURPOSE, unplaced=True
    )
    second = await make_node(client, project_id, "Sentry", unplaced=True)
    third = await make_node(client, project_id, "Search", unplaced=True)
    nested = await make_node(client, project_id, "Gate", unplaced=True)
    pending = await make_node(client, project_id, "Riddle", unplaced=True)
    fixed = await make_node(
        client, project_id, "Meet the captain", state="fixed", body=BODY
    )
    pinned = await make_node(client, project_id, "A locked archive", pinned=True)
    rough = await make_node(client, project_id, "A quiet road")
    idea_response = await client.post(
        f"/api/projects/{project_id}/ideas", json={"text": "An idea for the seal"}
    )
    assert idea_response.status_code == 201
    idea_id = idea_response.json()["id"]
    moves = [
        piece(first),
        piece(second, first),
        gap(second),
        piece(third, "g1"),
        piece(nested, parent_id=first),
    ]
    proposed = ordering(
        moves,
        [{"node_id": pending, "reason": "There is no clue yet."}],
        [{"idea_id": idea_id, "after_id": "g1", "reason": REASON}],
    )
    path, run = await run_arrange(client, configured, [proposed])
    assert run["status"] == "succeeded" and not run["partial"], run
    assert run["items"][0]["content"] == proposed["content"]
    assert run["manifest"]["prompts"] == {"_frame": "3", "arrange": "1"}
    assert run["manifest"]["nodes"] == {
        node_id: 1
        for node_id in [first, second, third, nested, pending, fixed, pinned, rough]
    }
    assert fake.request.max_tokens == 12000
    assert fake.request.system_block().content == "\n\n".join(
        read_prompt(f"{name}.md")[1] for name in ("_frame", "arrange")
    )
    nearby = sent_surroundings(fake)
    assert [row["id"] for row in nearby["here"]] == [
        first,
        second,
        third,
        nested,
        pending,
    ]
    assert nearby["here"][0]["body"] == BODY
    assert [row["id"] for row in nearby["placed"]] == [fixed, pinned]
    assert nearby["placed"][0]["body"] == BODY
    assert "downstream" not in nearby

    endpoint = item_path(path, run["items"][0])
    url = outline_url(project_id)
    before = (await client.get(url, params={"bodies": True})).json()
    invalid(
        await client.post(endpoint, json={"moves": moves[1:]}), "body.moves.0.after_id"
    )
    assert (await client.get(url, params={"bodies": True})).json() == before
    assert (await client.get(path)).json()["items"][0]["state"] == "open"

    response = await client.post(endpoint, json={"moves": moves})
    assert response.status_code == 201, response.text
    assert response.json()["item"]["state"] == "picked"
    fresh = (await client.get(url, params={"bodies": True})).json()
    tree = fresh["tree"]
    inserted = tree[2]
    assert [row["id"] for row in tree] == [
        first,
        second,
        inserted["id"],
        third,
        fixed,
        pinned,
        rough,
    ]
    assert [row["id"] for row in tree[0]["children"]] == [nested]
    assert inserted["origin_item_id"] == run["items"][0]["id"]
    assert (
        inserted["title"],
        inserted["purpose"],
        inserted["body"],
        inserted["state"],
    ) == ("Trace the seal", "Set up the search", None, "open")
    for row, previous in zip(
        [tree[0], tree[1], tree[3], tree[0]["children"][0], fresh["unplaced"][0]],
        before["unplaced"],
        strict=True,
    ):
        for field in ("id", "title", "body", "purpose"):
            assert row[field] == previous[field]
        assert row["revision"] == (1 if previous["id"] == pending else 2)
    assert [row["id"] for row in fresh["unplaced"]] == [pending]
    assert all(
        value not in caplog.text
        for value in (BODY, PURPOSE, REASON, "An idea for the seal")
    )


async def test_arrange_caps_here_and_can_adopt_a_piece_from_the_map(client, configured):
    owner, project_id, fake, ai = configured
    async with project_writer(ai.meter.write, owner, project_id) as (session, project):
        repo = ProjectChildRepository(session, OutlineNode, project, true())
        # Insert in reverse list order to exercise ordering by unplaced_order.
        rows = [
            await repo.create(
                title=f"Fragment {index}",
                body=BODY,
                entity_ids=[],
                unplaced_order=index,
            )
            for index in range(201, 0, -1)
        ]
    ids = [str(row.id) for row in reversed(rows)]
    moves = [piece(ids[-1])]
    proposed = ordering(moves)
    path, run = await run_arrange(client, configured, [proposed])
    assert run["status"] == "succeeded" and not run["partial"], run
    assert run["items"][0]["content"] == proposed["content"]

    here = sent_surroundings(fake)["here"]
    assert [row["id"] for row in here] == ids[:200]
    assert all(row["body"] == BODY for row in here)
    outline = json.loads(
        next(
            message.content.split("\n", 1)[1]
            for message in fake.request.messages
            if message.content.startswith("OUTLINE\n")
        )
    )
    assert outline["unplaced"] == [
        f"{node_id} [rough] Fragment {index}"
        for index, node_id in enumerate(ids, start=1)
    ]
    assert run["manifest"]["nodes"] == dict.fromkeys(ids, 1)
    assert run["manifest"]["surroundings"] == ids[:200]

    response = await client.post(
        item_path(path, run["items"][0]), json={"moves": moves}
    )
    assert response.status_code == 201, response.text
    assert response.json()["item"]["state"] == "picked"
    fresh = (await client.get(outline_url(project_id))).json()
    assert [row["id"] for row in fresh["tree"]] == ids[-1:]
    assert [row["id"] for row in fresh["unplaced"]] == ids[:200]


async def test_arrange_spreads_fixed_nodes_in_tree_order_and_includes_pins(
    client, configured
):
    _, project_id, fake, _ = configured
    fragment = await make_node(client, project_id, "Loose fragment", unplaced=True)
    fixed = {"state": "fixed", "body": BODY}
    response = await client.post(
        f"{outline_url(project_id)}/bulk",
        json={
            "nodes": [
                {
                    "title": f"Chapter {chapter}",
                    **fixed,
                    "children": [
                        {"title": f"Scene {scene}", **fixed} for scene in range(19)
                    ]
                    + [
                        {
                            "title": f"Destination {chapter}",
                            "pinned": True,
                            "body": BODY,
                            "state": "rough" if chapter == 0 else "fixed",
                        }
                    ],
                }
                for chapter in range(3)
            ]
        },
    )
    assert response.status_code == 201, response.text
    tree = [row for root in response.json() for row in [root, *root["children"]]]
    fixed_ids = [row["id"] for row in tree if not row["pinned"]]
    pinned_ids = {row["id"] for row in tree if row["pinned"]}

    _, run = await run_arrange(client, configured, [ordering([piece(fragment)])])
    assert run["status"] == "succeeded" and not run["partial"], run
    placed = sent_surroundings(fake)["placed"]
    sent_ids = [row["id"] for row in placed]
    assert [row["id"] for row in placed if row["pinned"]] == [
        row["id"] for row in tree if row["pinned"]
    ]
    assert all(row["body"] == BODY for row in placed)
    assert sent_ids == [row["id"] for row in tree if row["id"] in sent_ids]
    indices = [
        fixed_ids.index(node_id) for node_id in sent_ids if node_id not in pinned_ids
    ]
    assert len(indices) == 20
    assert (indices[0], indices[-1]) == (0, 59)
    assert all(right - left in {3, 4} for left, right in pairwise(indices))


@pytest.mark.parametrize("fixed_count", [20, 21])
async def test_arrange_fixed_context_at_limit(client, configured, fixed_count):
    _, project_id, fake, _ = configured
    fragment = await make_node(client, project_id, "Loose fragment", unplaced=True)
    response = await client.post(
        f"{outline_url(project_id)}/bulk",
        json={
            "nodes": [
                {"title": f"Fixed scene {index}", "state": "fixed", "body": BODY}
                for index in range(fixed_count)
            ]
            + [{"title": "Destination", "pinned": True, "body": BODY}]
        },
    )
    assert response.status_code == 201, response.text
    nodes = response.json()
    fixed_ids = [row["id"] for row in nodes[:-1]]

    _, run = await run_arrange(client, configured, [ordering([piece(fragment)])])
    assert run["status"] == "succeeded" and not run["partial"], run
    placed = sent_surroundings(fake)["placed"]
    assert len(placed) == 21
    assert placed[-1]["id"] == nodes[-1]["id"] and placed[-1]["pinned"]
    assert all(row["body"] == BODY for row in placed)
    sent_fixed_ids = [row["id"] for row in placed[:-1]]
    assert sent_fixed_ids == [
        node_id for node_id in fixed_ids if node_id in sent_fixed_ids
    ]
    assert (sent_fixed_ids[0], sent_fixed_ids[-1]) == (fixed_ids[0], fixed_ids[-1])


async def test_arrange_ideas_context_is_scoped_capped_and_optional(client, configured):
    owner, project_id, fake, ai = configured
    first = await make_node(client, project_id, "One piece", unplaced=True)
    second = await make_node(client, project_id, "Next piece", unplaced=True)
    long_text = "a" * 300 + "Truncated"
    async with project_writer(ai.meter.write, owner, project_id) as (session, project):
        repo = ProjectChildRepository(session, Idea, project, true())
        start = datetime(2026, 1, 1, tzinfo=UTC)
        rows = [
            await repo.create(
                text=long_text, tags=["seal"], created_at=start + timedelta(days=i)
            )
            for i in range(101)
        ]
        await repo.create(text="Discarded", tags=[], status="discarded")
        await repo.create(text="Deleted", tags=[], deleted_at=start)
    note = {"idea_id": str(rows[-1].id), "after_id": first, "reason": REASON}
    proposed = ordering([piece(first), piece(second, first)], ideas=[note])
    _, run = await run_arrange(client, configured, [proposed])
    idea_messages = [
        message.content
        for message in fake.request.messages
        if message.content.startswith("IDEAS\n")
    ]
    assert len(idea_messages) == 1
    sent = json.loads(idea_messages[0].split("\n", 1)[1])
    ids = [str(row.id) for row in reversed(rows[1:])]
    assert sent == [
        {"id": value, "text": long_text[:300], "tags": ["seal"]} for value in ids
    ]
    assert run["manifest"]["ideas"] == ids
    assert run["items"][0]["content"]["ideas"] == [note]
    _, run = await run_arrange(
        client, configured, [proposed], options={"auto_context": False}
    )
    assert "ideas" not in run["manifest"]
    assert not any(
        message.content.startswith("IDEAS\n") for message in fake.request.messages
    )
    assert run["partial"] and run["items"][0]["content"]["ideas"] == []
    assert [row["id"] for row in sent_surroundings(fake)["here"]] == [first, second]


@pytest.mark.parametrize(
    "problem",
    [
        "unknown",
        "placed",
        "duplicate",
        "later",
        "gap_parent",
        "depth",
        "rewrite",
        "wrong_sibling",
        "duplicate_gap",
        "duplicate_leftover",
    ],
)
async def test_arrange_drops_invalid_orderings(client, configured, problem):
    _, project_id, _, _ = configured
    first = await make_node(client, project_id, "First", unplaced=True)
    second = await make_node(client, project_id, "Second", unplaced=True)
    root = await make_node(client, project_id, "Root")
    child = await make_node(client, project_id, "Child", parent_id=root)
    grandchild = await make_node(client, project_id, "Grandchild", parent_id=child)
    leaf = await make_node(client, project_id, "Leaf", parent_id=grandchild)
    bad = {
        "unknown": [piece(str(uuid4()))],
        "placed": [piece(root)],
        "duplicate": [piece(first), piece(first)],
        "later": [piece(first, second), piece(second)],
        "gap_parent": [gap(), piece(first, parent_id="g1")],
        "depth": [piece(first, parent_id=leaf)],
        "rewrite": [{**piece(first), "body": "A replacement"}],
        "wrong_sibling": [piece(first, after_id=child)],
        "duplicate_gap": [gap(), gap()],
        "duplicate_leftover": [piece(first)],
    }[problem]
    malformed = ordering(
        bad,
        [{"node_id": first, "reason": REASON}]
        if problem == "duplicate_leftover"
        else [],
    )
    good = ordering(
        [piece(first), piece(second, first)],
        [{"node_id": str(uuid4()), "reason": REASON}],
        [{"idea_id": str(uuid4()), "after_id": None, "reason": REASON}],
    )
    _, run = await run_arrange(client, configured, [malformed, good])
    assert run["status"] == "succeeded" and run["partial"], run
    assert len(run["items"]) == 1
    assert run["items"][0]["content"] == {
        **good["content"],
        "leftover": [],
        "ideas": [],
    }


@pytest.mark.parametrize("change", ["edited", "placed", "deleted"])
async def test_arrange_refuses_changed_piece(client, configured, change):
    _, project_id, _, _ = configured
    first = await make_node(client, project_id, "First", unplaced=True)
    second = await make_node(client, project_id, "Second", unplaced=True)
    moves = [piece(first), piece(second, first)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    url = f"{outline_url(project_id)}/{second}"
    if change == "edited":
        assert (
            await client.patch(url, json={"purpose": "New purpose", "revision": 1})
        ).status_code == 200
    elif change == "placed":
        assert (
            await client.post(f"{url}/move", json={"parent_id": None, "revision": 1})
        ).status_code == 200
    else:
        assert (await client.delete(url, params={"revision": 1})).status_code == 204
    response = await client.post(
        item_path(path, run["items"][0]), json={"moves": moves, "accept_changes": True}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "assist.anchor_changed"
    assert (await client.get(f"{outline_url(project_id)}/{first}")).json()[
        "position"
    ] is None


@pytest.mark.parametrize("change", ["edited", "moved", "deleted"])
async def test_arrange_rechecks_placed_reference(client, configured, change):
    _, project_id, _, _ = configured
    parent = await make_node(client, project_id, "Parent")
    ref = await make_node(client, project_id, "Reference", parent_id=parent)
    first = await make_node(client, project_id, "First", unplaced=True)
    moves = [piece(first, ref, parent)]
    path, run = await run_arrange(client, configured, [ordering(moves)])
    url = f"{outline_url(project_id)}/{ref}"
    if change == "deleted":
        assert (await client.delete(url, params={"revision": 1})).status_code == 204
    elif change == "edited":
        assert (
            await client.patch(
                url, json={"title": "A revised reference", "revision": 1}
            )
        ).status_code == 200
    else:
        assert (
            await client.post(f"{url}/move", json={"parent_id": parent, "revision": 1})
        ).status_code == 200
    await make_node(client, project_id, "New unplaced", unplaced=True)
    await make_node(client, project_id, "New placed")
    endpoint = item_path(path, run["items"][0])
    response = await client.post(endpoint, json={"moves": moves})
    if change == "deleted":
        invalid(response, "body.moves.0.after_id")
        # An author can edit out the missing reference.
        response = await client.post(
            endpoint, json={"moves": [piece(first, parent_id=parent)]}
        )
    else:
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "assist.outline_changed"
        assert response.json()["error"]["params"] == {
            "changed": [ref],
            "added": [],
            "removed": [],
        }
        response = await client.post(
            endpoint, json={"moves": moves, "accept_changes": True}
        )
    assert response.status_code == 201, response.text


async def test_arrange_rolls_back_if_a_later_write_fails(
    client, configured, monkeypatch
):
    _, project_id, _, _ = configured
    first = await make_node(client, project_id, "First", unplaced=True)
    moves = [piece(first), gap(after_id=first)]
    path, run = await run_arrange(client, configured, [ordering(moves)])

    async def fail_create(store, *_args):
        placed = await store.get(UUID(first))
        assert placed.position is not None and placed.revision == 2
        raise AppError("assist.not_adoptable", 409)

    monkeypatch.setattr(OutlineStore, "_insert_nodes", fail_create)
    response = await client.post(
        item_path(path, run["items"][0]), json={"moves": moves}
    )
    assert response.status_code == 409
    fresh = (await client.get(outline_url(project_id))).json()
    assert fresh["tree"] == []
    assert [row["id"] for row in fresh["unplaced"]] == [first]
    assert fresh["unplaced"][0]["revision"] == 1
    assert (await client.get(path)).json()["items"][0]["state"] == "open"
