import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert

from app.db.base import utc_now
from app.db.models import Entity
from app.services.assist.tools import read_prompt
from app.services.entity_data import EntityContent
from tests.isolation.test_adoption import item_path, make_node, outline_url
from tests.isolation.test_assist import PREFIX, enqueue, option, terminal
from tests.isolation.test_assist import configured as configured

GAP = {"kind": "answer", "content": {"text": "Nobody repairs the invented clock."}}
NOTE = "Make room for the invented clock guild."


def figure(title, *, kind="character", enters_at=None):
    item = option(title)
    content = item["content"]
    content.update(
        name=title,
        kind=kind,
        who="An invented horologist",
        wants="To keep the shop open",
        own_logic="Repairs keep the town in sync.",
        methods="Trades spare springs",
        line="Will not copy the town seal.",
        not_a_mask="Won't use debts to boss the apprentices.",
        ties=[],
        enters_at=enters_at,
        scale="recurring",
    )
    first = {**content["nodes"][0], "title": "A broken clock", "entity_names": [title]}
    second = {**first, "title": "The bell rings again"}
    content["nodes"] = [first, second]
    return item


async def run_tool(client, configured, items, anchor=None, **kwargs):
    _, project_id, fake, _ = configured
    fake.response = json.dumps({"items": items})
    run = await enqueue(
        client,
        project_id,
        tool="enrich_cast",
        anchor=anchor or {},
        input={"note": NOTE},
        **kwargs,
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    return path, await terminal(client, path)


@pytest.mark.parametrize("whole", [True, False])
async def test_two_node_run_and_atomic_adoption(client, configured, caplog, whole):
    _, project_id, fake, _ = configured
    caplog.set_level("DEBUG")
    first = await make_node(
        client, project_id, "The tower clock is slow", state="fixed"
    )
    last = await make_node(client, project_id, "The bell is needed", state="rough")
    anchor = {} if whole else {"after_id": first, "before_id": last}
    path, run = await run_tool(
        client,
        configured,
        [GAP, figure("First", enters_at=last), figure("Second"), figure("Third")],
        anchor,
    )
    assert run["status"] == "succeeded" and not run["partial"], run
    assert run["manifest"]["roster"] == {}
    assert run["manifest"]["prompts"] == {
        "_frame": "3",
        "enrich_cast": "2",
        "_options": "1",
    }
    assert run["items"][0]["kind"] == "answer"
    assert run["items"][0]["state"] == "open"
    assert run["items"][0]["content"] == GAP["content"]
    item = run["items"][1]
    expected = figure("First", enters_at=last)["content"]
    assert {key: item["content"][key] for key in expected if key != "nodes"} == {
        key: value for key, value in expected.items() if key != "nodes"
    }
    assert fake.request.max_tokens == 16000
    assert fake.request.system_block().content == "\n\n".join(
        read_prompt(f"{name}.md")[1] for name in ("_frame", "enrich_cast", "_options")
    )
    assert fake.request.json_schema is not None
    assert fake.request.messages[4].content == "ROSTER\n[]"
    assert not fake.request.messages[3].cache and fake.request.messages[4].cache
    assert item["content"]["nodes"][0]["entity_ids"] == ["new:0"]
    assert item["content"]["nodes"][0]["entity_names"] == []
    assert all(
        text not in caplog.text
        for text in (NOTE, GAP["content"]["text"], expected["who"])
    )

    endpoint = item_path(path, item)
    nodes = item["content"]["nodes"]
    cards = item["content"]["cards"]
    response = await client.post(endpoint, json={"nodes": nodes})
    assert response.status_code == 422
    assert response.json()["error"]["params"]["errors"] == [
        {"field": "body.cards", "type": "assist_figure_card_required"}
    ]
    bad_node = (
        {**nodes[1], "children": [{"title": "An invalid nested draft"}]}
        if whole
        else {**nodes[1], "entity_ids": [str(uuid4())]}
    )
    response = await client.post(
        endpoint, json={"nodes": [nodes[0], bad_node], "cards": cards}
    )
    assert response.status_code == 422, response.text
    if whole:
        assert response.json()["error"]["params"]["errors"] == [
            {"field": "body.nodes.1.children", "type": "outline_has_children"}
        ]
    entities = f"/api/projects/{project_id}/entities"
    assert (await client.get(entities)).json() == []
    outline = (await client.get(outline_url(project_id))).json()
    assert len(outline["tree"]) == 2 and not outline["unplaced"]
    assert (await client.get(path)).json()["items"][1]["state"] == "open"

    response = await client.post(
        endpoint,
        json={"nodes": nodes, "cards": [{**cards[0], "name": "Edited figure"}]},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    card_id = result["entity_ids"][0]
    assert result["item"]["state"] == "picked"
    assert (await client.get(f"{entities}/{card_id}")).json()["name"] == "Edited figure"
    assert [row["title"] for row in result["nodes"]] == [row["title"] for row in nodes]
    assert all(
        [entity["id"] for entity in row["entities"]] == [card_id]
        and row["origin_item_id"] == item["id"]
        for row in result["nodes"]
    )
    node_ids = [row["id"] for row in result["nodes"]]
    outline = (await client.get(outline_url(project_id))).json()
    if whole:
        assert [row["id"] for row in outline["unplaced"]] == node_ids
        assert [row["id"] for row in outline["tree"]] == [first, last]
    else:
        assert [row["id"] for row in outline["tree"]] == [first, *node_ids, last]


async def test_card_composition_and_reuse_instead_of_duplicate(client, configured):
    _, project_id, _, _ = configured
    entities = f"/api/projects/{project_id}/entities"

    async def card(name, *aliases):
        response = await client.post(
            entities, json={"name": name, "kind": "character", "aliases": aliases}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    exact = await card("Clockkeeper", "Keeper")
    alias = await card("Spring maker", "Maker", "Clockkeeper")
    await card("Other maker", "Keeper")
    node = await make_node(client, project_id, "First ringing")
    character = figure("First", enters_at=node)
    character["content"].update(
        ties=[
            {"name": "Clockkeeper", "how": "Repairs a clock"},
            {"name": "Maker", "how": "Owes a spring"},
            {"name": "Keeper", "how": "An ambiguous lead"},
            {"name": "Unknown", "how": "A fictional debt"},
        ]
    )
    faction = figure("Second", kind="faction", enters_at=str(uuid4()))
    faction["content"].update(own_logic="r" * 2000, line="l" * 2000)
    path, run = await run_tool(
        client,
        configured,
        [
            character,
            GAP,
            faction,
            figure("cLoCkKeEpEr"),
            figure("mAkEr"),
            figure("Third"),
        ],
    )
    assert run["status"] == "succeeded" and run["partial"]
    assert [item["kind"] for item in run["items"]] == [
        "answer",
        "option",
        "option",
        "option",
        "option",
        "option",
    ]
    first, second, known, same_alias, third = [
        item["content"] for item in run["items"][1:]
    ]
    assert [item["name"] for item in (first, second, known, same_alias, third)] == [
        "First",
        "Second",
        "cLoCkKeEpEr",
        "mAkEr",
        "Third",
    ]
    assert first["enters_at"] == node and second["enters_at"] is None
    assert first["ties"] == [
        {**tie, "written": written}
        for tie, written in zip(
            character["content"]["ties"], (True, True, False, False), strict=True
        )
    ]

    character_card = EntityContent.model_validate(first["cards"][0])
    assert character_card.kind == "character" and character_card.summary == first["who"]
    data = character_card.validated_data().model_dump(mode="json")
    assert data["persona"] == {
        "role": first["who"],
        "goals": first["wants"],
        "temperament": f"{first['methods']}\n{first['line']}",
        "background": first["own_logic"],
        "appearance": None,
        "voice": None,
    }
    assert data["true_self"] is None
    assert data["relations"] == [
        {"entity_id": exact, "label": "Repairs a clock"},
        {"entity_id": alias, "label": "Owes a spring"},
    ]
    faction_card = EntityContent.model_validate(second["cards"][0])
    assert faction_card.kind == "faction" and faction_card.summary == second["who"]
    data = faction_card.validated_data().model_dump(mode="json")
    assert (
        data["description"]
        == f"{second['who']}\n{second['wants']}\n{second['own_logic']}"[:2000]
    )
    assert data["practice"] == f"{second['methods']}\n{second['line']}"[:2000]
    item_id = run["items"][4]["id"]
    endpoint = f"{path}/items/{item_id}/adopt"
    duplicate = await client.post(
        endpoint, json={"nodes": same_alias["nodes"], "cards": same_alias["cards"]}
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "assist.figure_card_exists"
    assert duplicate.json()["error"]["params"]["card_ids"] == [alias]
    reused = await client.post(
        endpoint, json={"nodes": same_alias["nodes"], "existing_card_id": alias}
    )
    assert reused.status_code == 201
    assert reused.json()["entity_ids"] == []
    assert all(node["entities"][0]["id"] == alias for node in reused.json()["nodes"])
    adoption_id = reused.json()["adoption"]["id"]
    undo = await client.post(
        f"/api/projects/{project_id}/assist/adoptions/{adoption_id}/undo"
    )
    assert undo.status_code == 200
    assert (await client.get(f"{entities}/{alias}")).status_code == 200


async def test_roster_is_scoped_capped_and_only_sent_to_enrich_cast(
    client, configured, engine
):
    owner, project_id, fake, _ = configured
    now = utc_now()
    # Deterministic tie break on ids when the database timestamps match.
    cards = [
        {
            "id": UUID(int=index + 100),
            "owner_id": owner,
            "project_id": project_id,
            "kind": "character" if index % 2 else "faction",
            "name": f"Roster entry {index}",
            "aliases": [f"Alias {index}"],
            "summary": "x" * 121,
            "data": {"schema_version": 1},
            "sources": [],
            "revision": 2,
            "created_at": now,
            "deleted_at": None,
        }
        for index in range(301)
    ]
    async with engine.begin() as connection:
        await connection.execute(
            insert(Entity.__table__),
            [
                *cards,
                {
                    **cards[0],
                    "id": UUID(int=98),
                    "kind": "place",
                    "name": "The excluded shop",
                },
                {
                    **cards[0],
                    "id": UUID(int=99),
                    "deleted_at": now,
                    "name": "Deleted figure",
                },
            ],
        )
    _, run = await run_tool(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third")],
        options={"auto_context": False},
    )
    roster = json.loads(fake.request.messages[4].content.split("\n", 1)[1])
    assert len(roster) == 300
    assert roster[0] == {
        "name": cards[0]["name"],
        "kind": "faction",
        "aliases": ["Alias 0"],
        "summary": "x" * 120,
    }
    assert roster[-1]["name"] == cards[299]["name"]
    assert run["manifest"]["roster"] == {str(row["id"]): 2 for row in cards[:300]}
    assert run["manifest"]["entities"] == {}

    fake.response = json.dumps({"items": [GAP]})
    question = await enqueue(client, project_id)
    detail = await terminal(
        client, f"{PREFIX.format(project_id=project_id)}/{question['id']}"
    )
    assert "roster" not in detail["manifest"]
    assert all(
        not message.content.startswith("ROSTER\n") for message in fake.request.messages
    )


async def test_invalid_inputs_and_figure_text(client, configured):
    _, project_id, _, _ = configured
    node = await make_node(client, project_id, "First")
    url = PREFIX.format(project_id=project_id)
    for request in (
        {"anchor": {"node_id": node}, "input": {}},
        {"anchor": {}, "input": {"note": "x" * 2001}},
    ):
        response = await client.post(url, json={"tool": "enrich_cast", **request})
        assert response.status_code == 422
    invalid = figure("Too long")
    invalid["content"]["who"] = "x" * 2001
    _, run = await run_tool(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third"), invalid],
    )
    assert run["status"] == "succeeded" and run["partial"] and len(run["items"]) == 4


def test_architect_prompt_text():
    path = Path(__file__).resolve().parents[3] / "docs/tasks/014-enrich-cast.md"
    task = path.read_text(encoding="utf-8").split("### 3. Prompt", 1)[1]
    expected = task.split("\n\x60\x60\x60\n")[1].strip()
    output = task.split("Output format, appended: `", 1)[1].split("`", 1)[0]
    assert read_prompt("enrich_cast.md") == ("2", f"{expected}\n\n{output}")
    version, frame = read_prompt("_frame.md")
    assert version == "3" and "CAST, ROSTER, SURROUNDINGS, IDEAS" in frame
