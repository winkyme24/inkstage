import asyncio
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from app.ai.metering import calls
from app.ai.router import AiRouter
from app.db.models import ModelCall
from app.services.assist.tools import read_prompt
from tests.isolation.test_adoption import item_path, make_node, outline_url
from tests.isolation.test_assist import PREFIX, Script, enqueue
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_outline_assist_tools import (
    options,
    run_tool,
    sent_surroundings,
)

CHECKS = ("logic", "motive", "knowledge", "setting", "providence", "thread", "earned")
PROBLEM = "The invented courier loses the letter but delivers it."


def finding(*ids, check="logic", severity="hard", problem=PROBLEM, suggestion=None):
    return {
        "kind": "finding",
        "content": {
            "check": check,
            "severity": severity,
            "problem": problem,
            "suggestion": suggestion,
            "node_ids": list(ids),
        },
    }


async def test_finding_followups_are_recorded_once_and_keep_the_finding_open(
    client: AsyncClient, configured: tuple[UUID, UUID, Script, AiRouter]
) -> None:
    _, project, _, _ = configured
    left = await make_node(client, project, "Departure")
    right = await make_node(client, project, "Arrival")
    path, run = await run_tool(
        client, configured, "stress_test", {}, [finding(left, right)]
    )
    endpoint = f"{path}/items/{run['items'][0]['id']}"
    refused = await client.patch(
        endpoint,
        json={"followup": {"kind": "gap", "text": "Wrong place", "placement": {}}},
    )
    assert refused.status_code == 409
    gap = {"kind": "gap", "text": "Show a spare", "placement": {"after_id": left}}
    rule = {"kind": "rule", "text": "Every delivery has a sender."}
    for action in (gap, rule):
        first, second = await asyncio.gather(
            client.patch(endpoint, json={"followup": action}),
            client.patch(
                endpoint, json={"followup": {**action, "text": "A duplicate"}}
            ),
        )
        for response in (first, second):
            assert response.status_code == 200, response.text
            detail = response.json()
            assert detail[f"finding_{action['kind']}_created"]
            assert detail["state"] == "open"
        assert {
            response.json()["finding_followup_applied"] for response in (first, second)
        } == {True, False}
    detail = (await client.get(path)).json()["items"][0]
    assert detail["finding_gap_created"] and detail["finding_rule_created"]
    tree = (await client.get(outline_url(project))).json()["tree"]
    assert [tree[0]["id"], tree[2]["id"]] == [left, right]
    assert tree[1]["state"] == "open" and len(tree) == 3
    rules = (await client.get(f"/api/projects/{project}/rules")).json()
    assert len(rules) == 1 and rules[0]["applies_to"] == "logic"


async def test_all_check_categories_and_severities(client, configured, caplog):
    owner, project, fake, ai = configured
    caplog.set_level("DEBUG")
    body = "The courier drops the last letter."
    left = await make_node(client, project, "Departure", body=body)
    right = await make_node(client, project, "Arrival")
    root = f"/api/projects/{project}"
    settings = (await client.get(f"{root}/settings")).json()
    settings["rigour"] = {"logic": "low", "setting": "low"}
    assert (await client.put(f"{root}/settings", json=settings)).status_code == 200
    rule_ids = set()
    for category in (*CHECKS[:5], None):
        rule = await client.post(
            f"{root}/rules",
            json={"text": f"Invented waiver {category}", "applies_to": category},
        )
        assert rule.status_code == 201, rule.text
        rule_ids.add(rule.json()["id"])
    findings = [
        finding(
            left,
            right,
            check=check,
            severity=severity,
            problem=f"{PROBLEM} ({severity})",
            suggestion="Show a spare.",
        )
        for severity in ("hard", "soft", "minor")
        for check in CHECKS[:2]
    ] + [finding(left, check=check) for check in CHECKS[2:]]
    path, run = await run_tool(
        client, configured, "stress_test", {}, findings, options={"second_review": True}
    )

    assert run["status"] == "succeeded" and not run["partial"]
    assert [item["content"] for item in run["items"]] == [
        item["content"] for item in findings
    ]
    assert all(
        item["kind"] == "finding" and item["state"] == "open" for item in run["items"]
    )
    assert run["options"]["second_review"] is True
    assert run["independence"] is None
    assert len(run["manifest"]["steps"]) == 1
    assert run["manifest"]["prompts"] == {
        "_frame": read_prompt("_frame.md")[0],
        "stress_test": "1",
    }
    assert set(run["manifest"]["rules"]) == rule_ids
    assert set(run["manifest"]["nodes"]) == {left, right}
    assert run["manifest"]["surroundings"] == [left, right]
    assert [row["id"] for row in sent_surroundings(fake)["here"]] == [left, right]
    assert sent_surroundings(fake)["here"][0]["body"] == body
    assert fake.request.max_tokens == 8192
    assert fake.request.system_block().content == "\n\n".join(
        read_prompt(name)[1] for name in ("_frame.md", "stress_test.md")
    )
    assert (
        '"rigour": {"logic": "low", "setting": "low"}'
        in fake.request.messages[0].content
    )
    assert all(
        identifier in fake.request.messages[1].content for identifier in rule_ids
    )
    async with ai.meter.read() as session:
        attempts = await calls(session, owner).list(
            extra=(ModelCall.id == UUID(run["manifest"]["steps"][0]["call_id"]),)
        )
        assert [attempt.role for attempt in attempts] == ["review.logic"]

    item = run["items"][0]
    endpoint = f"{path}/items/{item['id']}"
    for state in ("ignored", "fixed", "open"):
        patched = await client.patch(endpoint, json={"state": state})
        assert patched.status_code == 200 and patched.json()["state"] == state
    response = await client.post(
        item_path(path, item), json={"nodes": [{"title": "A beat"}]}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "assist.not_adoptable"
    assert (
        await client.delete(f"{outline_url(project)}/{right}", params={"revision": 1})
    ).status_code == 204
    assert (await client.get(path)).json()["items"][0]["content"]["node_ids"] == [left]
    assert (await client.patch(endpoint, json={"state": "fixed"})).json()["content"][
        "node_ids"
    ] == [left]
    assert all(text not in caplog.text for text in (body, PROBLEM, "Invented waiver"))


@pytest.mark.parametrize("extra_roots", [0, 199])
async def test_whole_outline_here_contains_only_placed_nodes_up_to_cap(
    client: AsyncClient,
    configured: tuple[UUID, UUID, Script, AiRouter],
    extra_roots: int,
) -> None:
    _, project, fake, _ = configured
    fragment = await make_node(
        client, project, "Parked idea", body="An unplaced fragment.", unplaced=True
    )
    parent = await make_node(client, project, "Opening")
    child = await make_node(client, project, "First beat", parent_id=parent)
    placed = [parent, child]
    if extra_roots:
        response = await client.post(
            f"{outline_url(project)}/bulk",
            json={
                "nodes": [{"title": f"Turn {index}"} for index in range(extra_roots)]
            },
        )
        assert response.status_code == 201, response.text
        placed.extend(node["id"] for node in response.json())

    _, run = await run_tool(client, configured, "stress_test", {}, [])

    assert run["status"] == "succeeded"
    assert fake.request is not None
    outline = json.loads(
        next(
            message.content.removeprefix("OUTLINE\n")
            for message in fake.request.messages
            if message.content.startswith("OUTLINE\n")
        )
    )
    assert [line.split()[0] for line in outline["unplaced"]] == [fragment]
    assert [line.split()[0] for line in outline["tree"]] == placed
    assert [row["id"] for row in sent_surroundings(fake)["here"]] == placed[:200]
    assert run["manifest"]["surroundings"] == placed[:200]


async def test_empty_and_unanchorable_findings(
    client: AsyncClient, configured: tuple[UUID, UUID, Script, AiRouter]
) -> None:
    _, project, fake, _ = configured
    left = await make_node(client, project, "First")
    right = await make_node(client, project, "Second")
    unknown = str(uuid4())
    for items, expected, partial in (
        ([], [], False),
        ([finding(unknown)], [], True),
        (
            [finding(unknown, right), finding(left, check="pacing")],
            [finding(right)],
            True,
        ),
        (
            [finding(left, right), finding(right, left, problem=PROBLEM.upper())],
            [finding(left, right)],
            False,
        ),
    ):
        fake.response = json.dumps({"items": items})
        queued = await enqueue(client, project, tool="stress_test", anchor={}, input={})
        run_id = UUID(queued["id"])
        # A run removed from the runner has already finished.
        if task := fake.app.state.runner._tasks.get(run_id):
            await task
        response = await client.get(f"{PREFIX.format(project_id=project)}/{run_id}")
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "succeeded" and run["partial"] is partial
        assert [item["content"] for item in run["items"]] == [
            item["content"] for item in expected
        ]


async def test_span_includes_descendants_and_caps_unique_findings(client, configured):
    _, project, fake, _ = configured
    parent = await make_node(client, project, "Chapter")
    left = await make_node(client, project, "Left", parent_id=parent)
    middle = await make_node(client, project, "Middle", parent_id=parent)
    child = await make_node(client, project, "Child", parent_id=middle, body="A beat.")
    right = await make_node(client, project, "Right", parent_id=parent, pinned=True)
    findings = [finding(child, problem=f"Inconsistency {index}") for index in range(14)]
    _, run = await run_tool(
        client,
        configured,
        "stress_test",
        {"parent_id": parent, "after_id": left, "before_id": right},
        [findings[0], findings[0], *findings[1:]],
    )
    assert run["status"] == "succeeded" and run["partial"]
    assert [item["content"] for item in run["items"]] == [
        item["content"] for item in findings[:12]
    ]
    assert run["manifest"]["span"] == [middle]
    nearby = sent_surroundings(fake)
    assert [node["id"] for node in nearby["here"]] == [middle, child]
    assert [node["id"] for node in nearby["upstream"]] == [left]
    assert [node["id"] for node in nearby["downstream"]] == [right]
    assert [node["id"] for node in nearby["ancestors"]] == [parent]
    assert nearby["here"][1]["body"] == "A beat."
    rejected = await client.post(
        PREFIX.format(project_id=project),
        json={"tool": "stress_test", "anchor": {"node_id": middle}},
    )
    assert rejected.status_code == 422


async def test_flesh_out_two_options_and_open_anchor_without_fix(client, configured):
    _, project, _, _ = configured
    await make_node(client, project, "First")
    anchor = await make_node(client, project, "A thin node", state="open")
    items = options("flesh_out", count=2)
    items[1]["content"]["flavour"] = "surprise"
    path, run = await run_tool(
        client, configured, "flesh_out", {"node_id": anchor}, items
    )
    assert run["status"] == "succeeded" and not run["partial"]
    assert [item["content"]["flavour"] for item in run["items"]] == [
        "expected",
        "surprise",
    ]
    item = run["items"][1]
    reply = await client.post(
        item_path(path, item), json={"nodes": item["content"]["nodes"]}
    )
    assert reply.status_code == 201, reply.text
    assert len(reply.json()["nodes"]) == 3
    assert {node["parent_id"] for node in reply.json()["nodes"]} == {anchor}
    assert (await client.get(outline_url(project))).json()["tree"][1]["state"] == "open"


@pytest.mark.parametrize("tool", ["stress_test", "flesh_out"])
def test_architect_prompt_text(tool):
    task_path = (
        Path(__file__).resolve().parents[3] / "docs/tasks/017-stress-test-flesh-out.md"
    )
    task = task_path.read_text(encoding="utf-8")
    expected = task.split(f"`{tool}.md`:\n```\n", 1)[1].split("\n```", 1)[0]
    version, body = read_prompt(f"{tool}.md")
    instructions, output = body.rsplit("\n\n", 1)
    assert version == "1"
    assert instructions == expected
    assert output == (
        task.split("Output format, appended: `", 1)[1].split("`", 1)[0]
        if tool == "stress_test"
        else read_prompt("bridge.md")[1].rsplit("\n\n", 1)[1]
    )
