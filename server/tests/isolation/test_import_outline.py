import json

import pytest

from tests.isolation.test_adoption import item_path, make_node, outline_url
from tests.isolation.test_assist import PREFIX, enqueue, terminal
from tests.isolation.test_assist import configured as configured


def marker(title, starts_with, level=1, state="rough"):
    return {"title": title, "starts_with": starts_with, "level": level, "state": state}


def texts(nodes):
    for node in nodes:
        yield node["body"]
        yield from texts(node["children"])


async def import_result(client, configured, text, markers, **options):
    _, project_id, fake, _ = configured
    fake.response = json.dumps({"markers": markers})
    run = await enqueue(
        client, project_id, tool="import_outline", input={"text": text}, **options
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    detail = await terminal(client, path)
    assert detail["status"] == "succeeded", detail
    [item] = detail["items"]
    assert item["kind"] == "option"
    assert "".join(texts(item["content"]["nodes"])) == text
    assert fake.request.max_tokens == 8000
    assert detail["manifest"]["prompts"] == {"_frame": "1", "import_outline": "1"}
    return item_path(path, item), detail, item["content"]["nodes"]


async def test_import_keeps_every_character_and_can_adopt_on_empty_project(
    client, configured, caplog
):
    caplog.set_level("DEBUG")
    text = "　序言\r\nThe \tfirst beat.\r\n\r\nA second beat.\u00a0\nA third beat!\n"
    endpoint, run, nodes = await import_result(
        client,
        configured,
        text,
        [
            marker("Opening", "The first beat", state="fixed"),
            marker("Middle", "A second beat", level=2),
            marker("End", "A third beat", state="open"),
        ],
    )
    assert not run["partial"]
    assert nodes[0]["body"] == "　序言\r\nThe \tfirst beat.\r\n\r\n"
    assert nodes[0]["children"][0]["state"] == "rough"
    assert nodes[0]["state"] == "fixed" and nodes[1]["state"] == "open"
    reply = await client.post(endpoint, json={"nodes": nodes})
    assert reply.status_code == 201, reply.text
    assert "".join(texts(reply.json()["nodes"])) == text
    assert "first beat" not in caplog.text and "A second beat" not in caplog.text


async def test_import_clamps_at_place_and_matches_cards_by_name_or_alias(
    client, configured
):
    _, project_id, _, _ = configured
    chapter = await make_node(client, project_id, "Chapter")
    parent = await make_node(client, project_id, "Section", parent_id=chapter)
    left = await make_node(client, project_id, "Left", parent_id=parent, pinned=True)
    right = await make_node(
        client, project_id, "Right", parent_id=parent, state="fixed"
    )
    card_ids = []
    for name, aliases in [
        ("Mira", []),
        ("An author card", ["Dahlia"]),
        ("No match", []),
    ]:
        reply = await client.post(
            f"/api/projects/{project_id}/entities",
            json={"name": name, "kind": "character", "aliases": aliases},
        )
        assert reply.status_code == 201, reply.text
        card_ids.append(reply.json()["id"])
    text = "Mira goes east.\nDahlia goes west.\nThe third stays."
    markers = [
        marker("First", "Mira goes east", level=2),
        marker("Second", "Dahlia goes west", level=4),
        marker("Third", "The third stays", level=4),
    ]
    place = {"parent_id": parent, "after_id": left, "before_id": right}
    endpoint, run, nodes = await import_result(
        client, configured, text, markers, anchor=place
    )
    assert run["partial"]
    assert len(nodes) == 1
    assert len(nodes[0]["children"]) == 2
    assert set(run["manifest"]["entities"]) == set(card_ids[:2])
    _, manual_run, _ = await import_result(
        client,
        configured,
        text,
        markers,
        anchor=place,
        entity_ids=[card_ids[2]],
        options={"auto_context": False},
    )
    assert set(manual_run["manifest"]["entities"]) == {card_ids[2]}
    reply = await client.post(endpoint, json={"nodes": nodes})
    assert reply.status_code == 201, reply.text
    created = reply.json()["nodes"][0]
    tree = (await client.get(outline_url(project_id))).json()["tree"]
    assert [n["id"] for n in tree[0]["children"][0]["children"]] == [
        left,
        created["id"],
        right,
    ]


@pytest.mark.parametrize("paragraph", ["\r\n  \r\n", ""])
async def test_import_drops_bad_marker_and_splits_long_body_without_losing_text(
    client, configured, paragraph
):
    first = "The long start " + "a" * 3000 + paragraph
    continuation = "b" * 1100
    end = "The next event"
    text = first + continuation + end
    _, run, nodes = await import_result(
        client,
        configured,
        text,
        [
            marker("Long", "The long start"),
            marker("Dropped", "Does not occur"),
            marker("Next", "The next event"),
        ],
    )
    assert run["partial"]
    assert [node["title"] for node in nodes] == ["Long", "Long (2)", "Next"]
    assert nodes[0]["body"] == (first if paragraph else text[:4000])
    assert nodes[-1]["body"] == end


async def test_import_repeated_markers_take_the_next_occurrence(client, configured):
    text = "Repeated beat one. Repeated beat two. "
    _, run, nodes = await import_result(
        client,
        configured,
        text,
        [
            marker("First", "Repeated beat"),
            marker("Second", "Repeated beat"),
        ],
    )
    assert not run["partial"]
    assert [node["body"] for node in nodes] == [
        "Repeated beat one. ",
        "Repeated beat two. ",
    ]
