import asyncio
import json

import pytest

from app.ai.catalogue import Candidate, Catalogue, load_catalogue
from app.ai.errors import ContentRefused, OutcomeUnknown
from app.services.scene_data import PROSE_LIMIT
from tests.accounts.test_auth import login
from tests.isolation.test_assist import PREFIX, terminal
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_assist import project as create_project
from tests.isolation.test_scene_api import make_scene, path, send
from tests.isolation.test_scene_budget import set_budget
from tests.isolation.test_scene_generation import (
    Shot,
    enqueue_scene,
    see_progress,
    setup,
)


async def draft_scene(client, project, text):
    scene_id = (await make_scene(client, project))["id"]
    scene_url = f"{path(project)}/{scene_id}"
    await send(client, "PUT", f"{scene_url}/draft", json={"revision": 0, "text": text})
    return scene_id, scene_url


async def save_base(client, scene_url):
    return await send(
        client, "POST", f"{scene_url}/versions", status=201, json={"draft_revision": 1}
    )


def call_input(request):
    _, payload = request.messages[-1].content.rsplit("\nCALL INPUT\n", 1)
    return json.loads(payload)


async def test_revise_requires_room_before_snapshot_and_uses_the_first_model_that_fits(
    app, client, configured
):
    _, project, _, ai = configured
    draft_text = "水" * 12_000
    fake = setup(
        app,
        configured,
        [
            Shot("灯" * 400, token_per_character=True),
            Shot(draft_text, token_per_character=True),
        ],
    )
    seed_scene, _ = await draft_scene(client, project, "A light on the bridge.")
    seed = await enqueue_scene(
        client, project, seed_scene, {"direction": "Describe the light."}
    )
    assert (await terminal(client, seed))["status"] == "succeeded"

    scene_id, scene_url = await draft_scene(client, project, draft_text)
    inputs = {"draft_revision": 1, "instruction": "Keep the length."}
    preview_path = f"{scene_url}/context-preview"
    preview_body = {"tool": "scene_revise", **inputs}
    rejected_preview = await send(
        client, "POST", preview_path, status=409, json=preview_body
    )
    rejected_run = await enqueue_scene(
        client, project, scene_id, inputs, tool="scene_revise", status=409
    )
    for rejection in (rejected_preview, rejected_run):
        assert rejection["error"]["code"] == "scenes.revise_no_room"
        assert rejection["error"]["params"] == {"limit": 5993, "length": 12000}
    assert await send(client, "GET", f"{scene_url}/versions") == []
    assert len(fake.requests) == 1

    ai.catalogue = Catalogue(
        tiers=ai.catalogue.tiers,
        roles={
            "scene.writer": {
                "text.strong": (Candidate(provider="anthropic", model="roomy"),)
            }
        },
        output_limits={"anthropic": {"roomy": 32000}},
    )
    ai.meter.prices["anthropic"]["roomy"] = ai.meter.prices["anthropic"]["sample"]
    preview = await send(client, "POST", preview_path, json=preview_body)
    assert preview["output_cap_tokens"] == 15_400
    run = await enqueue_scene(client, project, scene_id, inputs, tool="scene_revise")
    detail = await terminal(client, run)
    assert detail["status"] == "succeeded"
    assert fake.models == ["sample", "roomy"]
    assert (
        fake.requests[-1].max_tokens == fake.requests[-1].needs_output_tokens == 15_400
    )
    [child] = [
        row
        for row in await send(client, "GET", f"{scene_url}/versions")
        if row["origin"] == "generated"
    ]
    assert child["stop"] is None
    assert (
        detail["manifest"]["scene_context"]["base_version_id"] == child["parent_ids"][0]
    )
    saved = await send(client, "GET", f"{scene_url}/versions/{child['id']}")
    assert saved["content"]["text"] == draft_text


def test_model_output_limits_are_validated(tmp_path):
    path = tmp_path / "models.yaml"
    template = (
        "tiers: {text.fast: [], text.strong: []}\n"
        "output_limits: {anthropic: {sample: %s}}\n"
    )
    path.write_text(template % "32000", encoding="utf-8")
    catalogue = load_catalogue(path)
    assert catalogue.output_limit("anthropic", "sample") == 32000
    assert catalogue.output_limit("anthropic", "other") == 8192
    for invalid in ('"32000"', "0", "-1", "32000.5", "true"):
        path.write_text(template % invalid, encoding="utf-8")
        with pytest.raises(ValueError, match="Invalid AI catalogue"):
            load_catalogue(path)


@pytest.mark.parametrize(
    ("repeat", "ending", "stop", "removed"),
    [
        (19_000, "\nThe light went out.", "end", 19_000),
        (19_000, "", "end", 19_000),
        (300, "\r\nThe light went out.", "end", 300),
        (50, " The light went out.", "end", 0),
        (500, "", "max_tokens", 500),
        (300, " A short interrupted ending.", "refusal", 300),
    ],
)
async def test_continuation_only_stores_new_words_after_a_repeated_base(
    app, client, configured, repeat, ending, stop, removed
):
    project = configured[1]
    base_text = "The gate was shut. " * 1000
    copied = base_text[:repeat] if stop == "max_tokens" else base_text[-repeat:]
    setup(app, configured, [Shot(" \n" + copied + ending, stop=stop)])
    scene_id, scene_url = await draft_scene(client, project, base_text)
    run = await enqueue_scene(
        client, project, scene_id, {"draft_revision": 1}, tool="scene_continue"
    )
    detail = await terminal(client, run)
    versions_url = f"{scene_url}/versions"
    children = [
        row
        for row in await send(client, "GET", versions_url)
        if row["origin"] == "generated"
    ]
    if not ending or stop == "refusal":
        assert children == []
        assert detail["status"] == "failed"
        return
    [child] = children
    saved = await send(client, "GET", f"{versions_url}/{child['id']}")
    assert child["stop"] is None
    continuation = ending if removed else " \n" + copied + ending
    assert saved["content"] == {
        "text": base_text + continuation,
        "remarks": (
            f"Kept all {len(base_text)} characters of the base "
            "and removed the writer's repeated opening."
        )
        if removed
        else None,
    }
    assert detail["manifest"]["steps"][0]["call_id"] == saved["manifest"]["call_id"]


async def test_continuation_matches_windows_line_breaks_and_preserves_the_seam(
    app, client, configured
):
    base = "The lamp burned.\r\nA cart stopped."
    seam = "\r\nThe light went out."
    setup(app, configured, [Shot("\t" + base.replace("\r\n", "\n") + seam)])
    scene_id, scene_url = await draft_scene(client, configured[1], base)
    run = await enqueue_scene(
        client, configured[1], scene_id, {"draft_revision": 1}, tool="scene_continue"
    )
    assert (await terminal(client, run))["status"] == "succeeded"
    [child] = [
        row
        for row in await send(client, "GET", f"{scene_url}/versions")
        if row["origin"] == "generated"
    ]
    saved = await send(client, "GET", f"{scene_url}/versions/{child['id']}")
    assert saved["content"]["text"] == base + seam


@pytest.mark.parametrize("tool", ["scene_revise", "scene_continue"])
async def test_scene_revision_uses_the_prepared_draft_after_the_author_edits_it(
    app, client, configured, tool, caplog
):
    project = configured[1]
    base_text = "小桥。\r\n\r\n灯还亮着。\t "
    model_text = "\n门开了。"
    held = asyncio.Event()
    fake = setup(
        app,
        configured,
        [Shot(f"{model_text}\n \t===REMARKS=== \nInvented note.", pause=held)],
    )
    scene_id, scene_url = await draft_scene(client, project, base_text)
    instruction = "让门打开。"
    inputs = {"draft_revision": 1, "instruction": instruction}
    preview = await send(
        client, "POST", f"{scene_url}/context-preview", json={"tool": tool, **inputs}
    )
    assert preview["calls"] == 1 and not fake.requests
    assert await send(client, "GET", f"{scene_url}/versions") == []

    run = await enqueue_scene(client, project, scene_id, inputs, tool=tool)
    versions_url = f"{scene_url}/versions"
    try:
        await see_progress(client, run, 1)
        [base] = await send(client, "GET", versions_url)
        assert base["saved_as"] == "base"
        assert (await send(client, "GET", f"{versions_url}/{base['id']}"))["content"][
            "text"
        ] == base_text
        await send(
            client, "PUT", f"{scene_url}/chosen", json={"version_id": base["id"]}
        )
        edited = await send(
            client,
            "PUT",
            f"{scene_url}/draft",
            json={"revision": 1, "text": "作者新写的句子。"},
        )
    finally:
        held.set()
    result = await terminal(client, run)
    assert result["status"] == "succeeded" and not result["partial"]
    assert result["cost_usd"] == "0.000000012"
    siblings = await send(client, "GET", versions_url)
    [generated] = [row for row in siblings if row["id"] != base["id"]]
    version = await send(client, "GET", f"{versions_url}/{generated['id']}")
    prefix = base_text if tool == "scene_continue" else ""
    assert version["content"] == {
        "text": prefix + model_text,
        "remarks": "Invented note.",
    }
    assert version["manifest"]["base_version_id"] == base["id"]
    assert version["parent_ids"] == [base["id"]]
    assert version["cost_usd"] == result["cost_usd"]
    assert (await send(client, "GET", f"{scene_url}/draft")) == edited
    assert (await send(client, "GET", scene_url))["chosen_version_id"] == base["id"]
    assert len(fake.requests) == 1
    label = "TEXT SO FAR" if tool == "scene_continue" else "BASE TEXT"
    assert call_input(fake.requests[0])[label] == base_text
    assert call_input(fake.requests[0])["INSTRUCTION"] == instruction
    assert not any(
        text in str(version["manifest"]) or text in caplog.text
        for text in (base_text, model_text, instruction)
    )


@pytest.mark.parametrize("tool", ["scene_revise", "scene_continue"])
async def test_erased_base_keeps_parent_link_without_server_copy(
    app, client, configured, tool
):
    project = configured[1]
    held = asyncio.Event()
    text = "The lantern was lit."
    fake = setup(app, configured, [Shot("The gate was open.", pause=held)])
    scene_id, scene_url = await draft_scene(client, project, text)
    base = await save_base(client, scene_url)
    base_url = f"{scene_url}/versions/{base['id']}"
    inputs = {"base_version_id": base["id"], "instruction": "Open the gate."}
    run = await enqueue_scene(client, project, scene_id, inputs, tool=tool)
    try:
        await see_progress(client, run, 1)
        await send(client, "DELETE", base_url, status=204)
    finally:
        held.set()
    detail = await terminal(client, run)
    assert detail["status"] == "succeeded"
    assert detail["partial"] is (tool == "scene_continue")
    await send(client, "GET", base_url, status=404)
    await enqueue_scene(client, project, scene_id, inputs, tool=tool, status=404)
    [row] = await send(client, "GET", f"{scene_url}/versions")
    child = await send(client, "GET", f"{scene_url}/versions/{row['id']}")
    assert child["parent_ids"] == [base["id"]]
    assert child["manifest"]["base_version_id"] == base["id"]
    assert child["content"]["text"] == "The gate was open."
    assert (
        text not in child["content"]["remarks"]
        and "erased" in child["content"]["remarks"]
    )
    assert child["stop"] == ("failed" if tool == "scene_continue" else None)
    assert len(fake.requests) == 1


async def test_continue_keeps_the_prefix_and_cuts_only_new_text_at_the_limit(
    app, client, configured
):
    project = configured[1]
    fake = setup(app, configured, [Shot("abcdef\n===REMARKS===\nA note.")])
    base_text = "灯" * (PROSE_LIMIT - 4)
    scene_id, scene_url = await draft_scene(client, project, base_text)
    base = await save_base(client, scene_url)
    run = await enqueue_scene(
        client,
        project,
        scene_id,
        {"base_version_id": base["id"]},
        tool="scene_continue",
    )
    await terminal(client, run)
    versions = await send(client, "GET", f"{scene_url}/versions")
    [row] = [version for version in versions if version["id"] != base["id"]]
    child = await send(client, "GET", f"{scene_url}/versions/{row['id']}")
    limit_remark = "The continuation was cut at the version limit. The base is intact."
    assert child["content"] == {
        "text": base_text + "abcd",
        "remarks": f"A note.\n{limit_remark}",
    }
    assert child["stop"] == "max_tokens"
    assert (
        "Target length for the continuation: 4 characters."
        in fake.requests[0].messages[-1].content
    )
    assert call_input(fake.requests[0])["target_length"] == 4
    blocked = {"base_version_id": child["id"]}
    preview = await send(
        client,
        "POST",
        f"{scene_url}/context-preview",
        status=409,
        json={"tool": "scene_continue", **blocked},
    )
    error = await enqueue_scene(
        client, project, scene_id, blocked, tool="scene_continue", status=409
    )
    assert (
        preview["error"]["code"]
        == error["error"]["code"]
        == "scenes.continuation_no_room"
    )
    assert len(fake.requests) == 1


@pytest.mark.parametrize("tool", ["scene_revise", "scene_continue"])
@pytest.mark.parametrize(
    ("shot", "kept", "stop"),
    [
        (Shot("===REMARKS===\nNo continuation."), False, None),
        (Shot("Too short", failure=OutcomeUnknown()), False, None),
        (Shot("New words. " * 20, failure=ContentRefused()), True, "failed"),
        (Shot("New words. " * 20, stop="refusal"), True, "failed"),
        (Shot("New words. " * 20, stop="max_tokens"), True, "max_tokens"),
    ],
)
async def test_scene_edit_uses_paid_output_rules(
    app, client, configured, tool, shot, kept, stop
):
    project = configured[1]
    fake = setup(app, configured, [shot])
    prefix = "The light stayed on. " * 12
    scene_id, scene_url = await draft_scene(client, project, prefix)
    base = await save_base(client, scene_url)
    run = await enqueue_scene(
        client,
        project,
        scene_id,
        {"base_version_id": base["id"], "instruction": "Open the gate."},
        tool=tool,
    )
    detail = await terminal(client, run)
    rows = await send(client, "GET", f"{scene_url}/versions")
    children = [row for row in rows if row["id"] != base["id"]]
    if kept:
        [row] = children
        version = await send(client, "GET", f"{scene_url}/versions/{row['id']}")
        assert version["content"]["text"] == (
            (prefix if tool == "scene_continue" else "") + shot.text
        )
        assert version["stop"] == stop
        if tool == "scene_revise" and stop == "max_tokens":
            assert "missing the end of the base" in version["content"]["remarks"]
    else:
        assert not children
        if shot.failure is None:
            assert detail["partial"]
            assert detail["items"][0]["content"]["text"] == "No continuation."
    assert len(fake.requests) == 1


@pytest.mark.parametrize("tool", ["scene_revise", "scene_continue"])
async def test_both_tools_estimate_and_obey_the_scene_budget(
    app, client, configured, tool
):
    project = configured[1]
    ai = configured[3]
    ai.meter.prices["anthropic"]["sample"].update(
        token_cache_write="0.001", token_cache_read="0.0001"
    )
    fake = setup(app, configured, [Shot("The bell rang."), Shot("The gate opened.")])
    scene_id, scene_url = await draft_scene(client, project, "There was a gate.")
    measured = await enqueue_scene(client, project, scene_id, {"direction": "Begin."})
    await terminal(client, measured)
    await set_budget(client, project, "0")
    inputs = {"draft_revision": 1, "instruction": "Open the gate."}
    preview = await send(
        client, "POST", f"{scene_url}/context-preview", json={"tool": tool, **inputs}
    )
    assert preview["calls"] == 1 and len(fake.requests) == 1
    assert all(size["estimate"]["source"] == "scene_calls" for size in preview["sizes"])
    rejected = await enqueue_scene(
        client, project, scene_id, inputs, tool=tool, status=409
    )
    assert rejected["error"]["code"] == "scenes.budget_reached"
    [only_measured] = await send(client, "GET", f"{scene_url}/versions")
    assert only_measured["saved_as"] == "generated" and len(fake.requests) == 1
    endpoint = PREFIX.format(project_id=project)
    queued = await send(
        client,
        "POST",
        endpoint,
        status=202,
        json={
            "tool": tool,
            "anchor": {"scene_id": scene_id},
            "input": inputs,
            "budget_confirmation": rejected["error"]["params"]["confirmation"],
        },
    )
    assert (await terminal(client, f"{endpoint}/{queued['id']}"))[
        "status"
    ] == "succeeded"
    assert len(fake.requests) == 2


@pytest.mark.parametrize("tool", ["scene_revise", "scene_continue"])
async def test_base_is_scoped_and_stale_draft_fails_before_dispatch(
    app, client, configured, account_factory, tool
):
    project = configured[1]
    fake = setup(app, configured, [])
    scene_id, scene_url = await draft_scene(client, project, "There was a gate.")
    _, other_scene_url = await draft_scene(client, project, "There was a bridge.")
    other_project = await create_project(client)
    _, other_project_url = await draft_scene(
        client, other_project, "There was a tower."
    )
    instruction = {"instruction": "Open the gate."}
    for source in (other_scene_url, other_project_url):
        other_base = await save_base(client, source)
        await enqueue_scene(
            client,
            project,
            scene_id,
            {"base_version_id": other_base["id"], **instruction},
            tool=tool,
            status=404,
        )
    stale = {"draft_revision": 0, **instruction}
    failed = await enqueue_scene(
        client, project, scene_id, stale, tool=tool, status=409
    )
    assert failed["error"]["code"] == "revision_conflict"
    assert await send(client, "GET", f"{scene_url}/versions") == []
    visitor = await account_factory()
    await login(client, visitor.email)
    await enqueue_scene(
        client,
        project,
        scene_id,
        {"draft_revision": 1, **instruction},
        tool=tool,
        status=404,
    )
    await send(
        client,
        "POST",
        f"{scene_url}/context-preview",
        status=404,
        json={"tool": tool, "draft_revision": 1, **instruction},
    )
    assert not fake.requests
