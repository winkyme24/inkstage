import json
from pathlib import Path

import pytest

from app.services.assist.tools import read_prompt
from tests.isolation.test_adoption import item_path, make_node, outline_url
from tests.isolation.test_assist import PREFIX, enqueue, option, terminal
from tests.isolation.test_assist import configured as configured

TOOLS = ["bridge", "justify", "ground_emotion", "flesh_out"]
PURPOSE = "An invented moment of recognition"
BODY = "An invented scene with a missing receipt"
NOTE = "An invented request to use a receipt"
JUSTIFY_FIELDS = {
    "why_it_happens": "The receipt is taken away.",
    "why_it_lasts": "The office remains shut for a season.",
}


def inputs(tool):
    return {"need": NOTE, "purpose": PURPOSE} if tool == "justify" else {"note": NOTE}


def options(tool, count=3):
    items = [option(title) for title in ("First", "Second", "Third", "Fourth", "Fifth")]
    for item, cause in zip(
        items,
        ("outside_constraint", "own_choice", "duty", "other", "other"),
        strict=True,
    ):
        item["content"]["nodes"][0]["entity_names"] = []
        if tool == "flesh_out":
            original = item["content"]["nodes"][0]
            item["content"]["nodes"] = [
                {**original, "title": f"Sample beat {index}"} for index in range(3)
            ]
        if tool == "justify":
            item["content"].update(JUSTIFY_FIELDS, cause_kind=cause)
    return items[:count]


async def run_tool(client, configured, tool, anchor, items, **kwargs):
    _, project_id, fake, _ = configured
    fake.response = json.dumps({"items": items})
    run = await enqueue(
        client, project_id, tool=tool, anchor=anchor, input=inputs(tool), **kwargs
    )
    path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    return path, await terminal(client, path)


def sent_surroundings(fake):
    return json.loads(
        next(
            message.content.split("\n", 1)[1]
            for message in fake.request.messages
            if message.content.startswith("SURROUNDINGS\n")
        )
    )


@pytest.mark.parametrize("tool", TOOLS)
async def test_runs_and_adopts_on_two_nodes(client, configured, caplog, tool):
    _, project_id, fake, _ = configured
    caplog.set_level("DEBUG")
    left = await make_node(
        client, project_id, "Receipt found", state="open", purpose=PURPOSE
    )
    right = await make_node(
        client, project_id, "Receipt returned", body=BODY, state="rough"
    )
    anchor = (
        {"after_id": left, "before_id": right}
        if tool == "bridge"
        else {"node_id": left}
    )
    path, run = await run_tool(client, configured, tool, anchor, options(tool))

    assert run["status"] == "succeeded" and not run["partial"], run
    assert run["manifest"]["prompts"] == {"_frame": "3", tool: "1", "_options": "1"}
    assert len(run["items"]) == 3
    assert run["manifest"]["surroundings"] == (
        [left, right] if tool == "bridge" else [left]
    )
    assert fake.request.max_tokens == (10000 if tool == "ground_emotion" else 12000)
    order = (
        ("_frame", "_options", tool)
        if tool == "flesh_out"
        else ("_frame", tool, "_options")
    )
    assert fake.request.system_block().content == "\n\n".join(
        read_prompt(f"{name}.md")[1] for name in order
    )
    assert NOTE in fake.request.messages[-1].content
    assert fake.request.json_schema is not None

    returned = run["items"][0]["content"]
    expected = options(tool)[0]["content"]
    assert returned == {
        **expected,
        "nodes": [{**node, "entity_ids": []} for node in expected["nodes"]],
    }
    nearby = sent_surroundings(fake)
    if tool == "bridge":
        assert [node["id"] for node in nearby["here"]] == [left, right]
        assert nearby["here"][-1]["body"] == BODY
        assert nearby["here"][-1]["state"] == "rough"
        assert nearby["upstream"] == nearby["downstream"] == []

    response = await client.post(
        item_path(path, run["items"][0]),
        json={"nodes": returned["nodes"], "fix_anchor": tool != "bridge"},
    )
    assert response.status_code == 201, response.text
    adopted = response.json()["nodes"][0]
    assert adopted["origin_item_id"] == run["items"][0]["id"]
    outline = (await client.get(outline_url(project_id))).json()["tree"]
    if tool == "bridge":
        assert [node["id"] for node in outline] == [left, adopted["id"], right]
    else:
        assert adopted["parent_id"] == left
        assert outline[0]["state"] == "fixed"
    assert all(
        text not in caplog.text
        for text in (BODY, PURPOSE, NOTE, returned["holds_because"])
    )


@pytest.mark.parametrize("end", ["before_id", "after_id"])
async def test_bridge_accepts_either_single_end(client, configured, end):
    _, project_id, fake, _ = configured
    node = await make_node(client, project_id, "A fixed end", body=BODY, state="fixed")
    path, run = await run_tool(
        client, configured, "bridge", {end: node}, options("bridge")
    )
    assert run["status"] == "succeeded" and not run["partial"]
    nearby = sent_surroundings(fake)
    assert [row["id"] for row in nearby["here"]] == [node]
    assert nearby["upstream"] == nearby["downstream"] == []
    assert nearby["place"] == {end: node}
    adopted = await client.post(
        item_path(path, run["items"][0]), json={"nodes": [{"title": "A beat"}]}
    )
    assert adopted.status_code == 201
    tree = (await client.get(outline_url(project_id))).json()["tree"]
    assert tree[0 if end == "after_id" else 1]["id"] == node


async def test_bridge_shows_intermediate_siblings_in_order(client, configured):
    _, project_id, fake, _ = configured
    left = await make_node(client, project_id, "Left")
    middle = await make_node(client, project_id, "Middle", body=BODY, state="open")
    right = await make_node(client, project_id, "Right", state="fixed")
    _, run = await run_tool(
        client,
        configured,
        "bridge",
        {"after_id": left, "before_id": right},
        options("bridge"),
    )
    assert run["manifest"]["span"] == [middle]
    nearby = sent_surroundings(fake)
    assert [node["id"] for node in nearby["here"]] == [left, middle, right]
    assert nearby["here"][1]["body"] == BODY
    assert nearby["upstream"] == nearby["downstream"] == []


@pytest.mark.parametrize("tool", ["justify", "ground_emotion", "flesh_out"])
async def test_children_are_here_and_count_as_surroundings(client, configured, tool):
    _, project_id, fake, _ = configured
    anchor = await make_node(
        client, project_id, "Anchor", purpose=PURPOSE, state="open"
    )
    first = await make_node(
        client, project_id, "Child one", parent_id=anchor, state="fixed"
    )
    second = await make_node(
        client, project_id, "Child two", parent_id=anchor, body=BODY
    )
    path, run = await run_tool(
        client, configured, tool, {"node_id": anchor}, options(tool)
    )
    nearby = sent_surroundings(fake)
    assert [node["id"] for node in nearby["here"]] == [anchor, first, second]
    assert nearby["here"][-1]["body"] == BODY
    assert nearby["upstream"] == nearby["downstream"] == []
    assert "placed" not in nearby
    assert run["manifest"]["span"] == []
    assert run["manifest"]["surroundings"] == [anchor, first, second]
    assert (
        await client.patch(
            f"{outline_url(project_id)}/{second}",
            json={"body": "Changed", "revision": 1},
        )
    ).status_code == 200
    body = {"nodes": [{"title": "A beat"}]}
    endpoint = item_path(path, run["items"][0])
    conflict = await client.post(endpoint, json=body)
    assert conflict.status_code == 409
    error = conflict.json()["error"]
    assert error["code"] == "assist.outline_changed"
    assert error["params"]["changed"] == [second]
    adoption = await client.post(endpoint, json={**body, "accept_changes": True})
    assert (
        adoption.status_code == 201
        and adoption.json()["nodes"][0]["parent_id"] == anchor
    )


@pytest.mark.parametrize("tool", TOOLS)
async def test_enqueue_checks_anchor_and_inputs(client, configured, tool):
    _, project_id, _, _ = configured
    first = await make_node(client, project_id, "With a purpose", purpose=PURPOSE)
    second = await make_node(client, project_id, "Without a purpose")
    anchor = (
        {"after_id": first, "before_id": second}
        if tool == "bridge"
        else {"node_id": first}
    )
    url = PREFIX.format(project_id=project_id)

    async def rejects(field, kind=None, **changes):
        response = await client.post(
            url, json={"tool": tool, "anchor": anchor, "input": inputs(tool), **changes}
        )
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert any(
            item["field"] == field and (kind is None or item["type"] == kind)
            for item in error["params"]["errors"]
        ), error

    await rejects("body.anchor", "assist_anchor_shape", anchor={})
    if tool == "bridge":
        await rejects("body.anchor", "assist_anchor_shape", anchor={"parent_id": first})
        await rejects("body.anchor", "assist_anchor_shape", anchor={"node_id": first})
        await rejects(
            "body.anchor.before_id",
            "assist_anchor_order",
            anchor={"after_id": second, "before_id": first},
        )
    else:
        await rejects("body.anchor", "assist_anchor_shape", anchor={"after_id": second})
    if tool == "justify":
        for value in ("", "x" * 2001):
            await rejects("body.input.need", input={"need": value})
        await rejects("body.input.need", input={})
        await rejects("body.input.purpose", input={"need": NOTE, "purpose": "x" * 2001})
        await rejects("body.input.need", input={"need": "bad\u0000text"})
    else:
        await rejects("body.input.note", input={"note": "x" * 2001})
    if tool == "ground_emotion":
        revision = 1
        for purpose in (None, "", " "):
            changed = await client.patch(
                f"{outline_url(project_id)}/{second}",
                json={"purpose": purpose, "revision": revision},
            )
            assert changed.status_code == 200
            revision = changed.json()["revision"]
            await rejects(
                "body.anchor.node_id",
                "assist_purpose_required",
                anchor={"node_id": second},
            )

    request_input = (
        {"need": "x" * 2000, "purpose": "x" * 2000}
        if tool == "justify"
        else {"note": "x" * 2000}
    )
    configured[2].response = json.dumps({"items": options(tool)})
    run = await enqueue(
        client, project_id, tool=tool, anchor=anchor, input=request_input
    )
    result = await terminal(client, f"{url}/{run['id']}")
    assert result["status"] == "succeeded" and not result["partial"]


@pytest.mark.parametrize("tool", TOOLS)
async def test_output_validation_keeps_usable_options(client, configured, tool):
    _, project_id, fake, _ = configured
    left = await make_node(client, project_id, "Anchor", purpose=PURPOSE)
    right = await make_node(client, project_id, "Destination")
    anchor = (
        {"after_id": left, "before_id": right}
        if tool == "bridge"
        else {"node_id": left}
    )

    for scenario in (
        "zero_surprises",
        "two_surprises",
        "invalid_option",
        "all_invalid",
        "truncated",
    ):
        items = options(tool, count=4)
        if scenario == "zero_surprises":
            items[2]["content"]["flavour"] = "expected"
        elif scenario == "two_surprises":
            items[0]["content"]["flavour"] = "surprise"
        elif scenario in {"invalid_option", "all_invalid"}:
            invalid = items[:1] if scenario == "invalid_option" else items
            for item in invalid:
                del item["content"][
                    "why_it_lasts" if tool == "justify" else "holds_because"
                ]
        fake.truncated = scenario == "truncated"
        _, run = await run_tool(client, configured, tool, anchor, items)
        if scenario in {"all_invalid", "truncated"}:
            assert run["status"] == "failed" and not run["items"]
            assert run["error_code"] == (
                "assist.output_truncated"
                if fake.truncated
                else "assist.unparseable_output"
            )
        else:
            assert run["status"] == "succeeded" and run["partial"]
            assert len(run["items"]) == (3 if scenario == "invalid_option" else 4)


async def test_only_other_cause_kind_can_repeat(client, configured):
    _, project_id, _, _ = configured
    node = await make_node(client, project_id, "Anchor")
    for cause_kind in ("outside_constraint", "other"):
        items = options("justify", count=5)
        items[1]["content"]["cause_kind"] = cause_kind
        _, run = await run_tool(client, configured, "justify", {"node_id": node}, items)
        assert run["status"] == "succeeded" and len(run["items"]) == 5
        assert run["partial"] is (cause_kind != "other")


@pytest.mark.parametrize("tool", ["bridge", "justify", "ground_emotion"])
def test_architect_prompt_text(tool):
    task_path = (
        Path(__file__).resolve().parents[3]
        / "docs/tasks/013-bridge-justify-ground-emotion.md"
    )
    task = task_path.read_text(encoding="utf-8")
    expected = task.split(f"`{tool}.md`:\n\x60\x60\x60\n", 1)[1].split(
        "\n\x60\x60\x60", 1
    )[0]
    version, body = read_prompt(f"{tool}.md")
    assert version == "1"
    instructions, output = body.rsplit("\n\n", 1)
    assert instructions == expected
    shared_output = task.split("and `ground_emotion.md`: `", 1)[1].split("`", 1)[0]
    if tool == "justify":
        assert output.startswith(shared_output.removesuffix("."))
        assert "why_it_happens, why_it_lasts and cause_kind" in output
        assert "one-line summary" in output
    else:
        assert output == shared_output
