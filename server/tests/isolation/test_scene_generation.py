import asyncio
import json
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from app.ai.errors import ContentRefused, OutcomeUnknown, ProviderUnavailable
from app.ai.metering import PendingAttempt, calls, pending_calls, recover_pending_calls
from app.ai.providers.fake import FakeAdapter
from app.ai.types import TextDelta, TextResult, Usage
from app.core.config import SERVER_DIR
from app.services import scene_generation
from app.services.assist.runs import (
    RunCreate,
    create_run,
    interrupt_stale_runs,
    project_runs,
)
from app.services.credentials import CredentialRepository
from app.services.scene_data import ScenePlan
from app.services.scenes import SceneStore
from tests.async_wait import active_timeout
from tests.isolation.test_assist import (
    PREFIX,
    run_timeout_details,
    terminal,
)
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scene_api import make_scene, path, send
from tests.isolation.test_scenes import generated, writer
from tests.test_identities import login


@dataclass
class Shot:
    text: str
    stop: str = "end"
    failure: Exception | None = None
    pause: asyncio.Event | None = None
    tail: str = ""
    token_per_character: bool = False


class ScenesFake(FakeAdapter):
    supports_json_schema = True

    def __init__(self, app, shots):
        self.app = app
        self.shots = shots
        self.requests = []
        self.models = []
        self.planner_requests = []
        self.planner_text = None
        self.checked_out = {}
        pool = app.state.session_factory.kw["bind"].pool

        @event.listens_for(pool, "checkout")
        def checkout(_connection, record, _proxy):
            self.checked_out[record] = asyncio.current_task()

        @event.listens_for(pool, "checkin")
        def checkin(_connection, record):
            self.checked_out.pop(record, None)

    @staticmethod
    def options():
        return [
            {
                "kind": "option",
                "content": {
                    "title": f"Approach {index}",
                    "flavour": "surprise" if index == 3 else "expected",
                    "opens_on": "A cart stops at the gate.",
                    "ends_on": "The bell rings.",
                    "carried_by": "The guard.",
                    "leaves_out": "The trip.",
                    "risk": "Losing the beats before the gate.",
                },
            }
            for index in range(1, 4)
        ]

    async def generate_text(self, request, credential):
        assert asyncio.current_task() not in self.checked_out.values()
        assert request.json_schema is not None
        self.planner_requests.append(request)
        return TextResult(
            text=self.planner_text or json.dumps({"items": self.options()}),
            stop_reason="end",
            usage=Usage(token_in=7, token_out=5),
        )

    async def stream_text(self, request, credential):
        assert asyncio.current_task() not in self.checked_out.values()
        shot = self.shots[len(self.requests)]
        self.requests.append(request)
        self.models.append(credential.model)
        if shot.token_per_character:
            output = (shot.text + shot.tail)[: request.max_tokens]
            if output:
                yield TextDelta(text=output)
            yield TextResult(
                text=output,
                stop_reason="max_tokens"
                if len(output) < len(shot.text + shot.tail)
                else "end",
                usage=Usage(token_in=7, token_out=len(output)),
            )
            return
        credential.usage = Usage(token_in=7, token_out=1)
        if shot.text:
            yield TextDelta(text=shot.text)
        if shot.pause is not None:
            await shot.pause.wait()
        if shot.failure is not None:
            raise shot.failure
        if shot.tail:
            yield TextDelta(text=shot.tail)
        yield TextResult(
            text=shot.text + shot.tail,
            stop_reason=shot.stop,
            usage=Usage(token_in=7, token_out=5),
        )


def setup(app, configured, shots):
    adapter = ScenesFake(app, shots)
    configured[3].adapters = {"anthropic": adapter}
    return adapter


async def enqueue_scene(
    client, project, scene_id, inputs, *, tool="scene_write", status=202
):
    url = PREFIX.format(project_id=project)
    run = await send(
        client,
        "POST",
        url,
        status=status,
        json={"tool": tool, "anchor": {"scene_id": scene_id}, "input": inputs},
    )
    return f"{url}/{run['id']}" if status == 202 else run


async def see_progress(client, url, position):
    try:
        async with active_timeout(60):
            while True:
                run = await send(client, "GET", url)
                assert run["status"] in ("queued", "running")
                if (
                    (progress := run["writing"])
                    and progress["position"] == position
                    and progress["text"]
                ):
                    return progress
                await asyncio.sleep(0.01)
    except TimeoutError as exc:
        exc.add_note(await run_timeout_details(client, url))
        raise


async def get_options(client, project, scene_id):
    url = await enqueue_scene(client, project, scene_id, {}, tool="scene_approaches")
    result = await terminal(client, url)
    assert result["status"] == "succeeded"
    return [row["id"] for row in result["items"]]


async def test_scene_submission_replays_receipt_and_refuses_stale_preview(
    app, client, configured
):
    adapter = setup(app, configured, [Shot("Rain reached the wooden sill.")])
    project = configured[1]
    scene = await make_scene(client, project)
    endpoint = PREFIX.format(project_id=project)
    first = {
        "anchor": {"scene_id": scene["id"]},
        "tool": "scene_write",
        "input": {"direction": "Follow the rain."},
        "session_id": str(uuid4()),
    }
    preview_url = f"{path(project)}/{scene['id']}/context-preview"
    preview_input = {"tool": first["tool"], **first["input"]}

    async def submission():
        preview = await send(client, "POST", preview_url, json=preview_input)
        [selected] = [
            size
            for size in preview["sizes"]
            if size["context_size"] == preview["selected_size"]
        ]
        return {"previous_run_id": None, "context_digest": selected["context_digest"]}

    first["scene_submission"] = await submission()
    await send(
        client,
        "PATCH",
        f"{path(project)}/{scene['id']}",
        json={"revision": scene["revision"], "brief": {"notes": "Keep the gate shut."}},
    )
    changed = await send(client, "POST", endpoint, json=first, status=409)
    assert changed["error"]["code"] == "scenes.preview_changed"
    assert not adapter.requests
    first["scene_submission"] = await submission()
    a, b = await asyncio.gather(
        send(client, "POST", endpoint, json=first, status=202),
        send(client, "POST", endpoint, json=first, status=202),
    )
    assert a["id"] == b["id"]
    result = await terminal(client, f"{endpoint}/{a['id']}")
    assert result["status"] == "succeeded"
    other_window = await send(
        client,
        "POST",
        endpoint,
        json={**first, "session_id": str(uuid4())},
        status=409,
    )
    assert other_window["error"]["code"] == "scenes.submission_changed"
    assert other_window["error"]["params"]["run_id"] == a["id"]
    found = await send(
        client,
        "GET",
        f"{endpoint}?scene_id={scene['id']}&session_id={first['session_id']}",
    )
    assert [row["id"] for row in found] == [a["id"]]
    assert len(adapter.requests) == 1


def test_runtime_prompts_match_the_appendix():
    design = (SERVER_DIR.parent / "docs/design/scene-workbench.md").read_text(
        encoding="utf-8"
    )
    for file in (
        "_writer.md",
        "_planner.md",
        "scene_approaches.md",
        "scene_write.md",
        "scene_revise.md",
        "scene_continue.md",
    ):
        found = re.search(
            rf"\*\*`{re.escape(file)}`\*\*[^\n]*\n```\n(.*?)\n```", design, re.S
        )
        assert found is not None
        actual = (SERVER_DIR / "app/prompts" / file).read_text(encoding="utf-8")
        assert actual == found[1] + "\n"


async def test_scene_versions_stream_separately_with_shared_blocks(
    app, client, configured, caplog, monkeypatch
):
    caplog.set_level("DEBUG")
    project = configured[1]
    first_held, held = asyncio.Event(), asyncio.Event()
    adapter = setup(
        app,
        configured,
        [
            Shot("The bell rang.\n===REMARKS===\nInvented one bell.", pause=first_held),
            Shot("The gate swung inward.", pause=held, stop="max_tokens"),
        ],
    )
    previous = await make_scene(client, project, "Before the crossing", placed=True)
    previous_url = f"{path(project)}/{previous['id']}"
    await send(
        client,
        "PUT",
        f"{previous_url}/draft",
        json={"revision": 0, "text": "The cart rolled downhill."},
    )
    await send(client, "PUT", f"{previous_url}/chosen", json={"draft_revision": 1})
    await send(
        client,
        "PUT",
        f"/api/projects/{project}/writing",
        json={
            "revision": 1,
            "style_samples": [{"label": "Sample", "text": "Wet wheels rattled past."}],
        },
    )
    scene = await make_scene(client, project, "At the gate", placed=True)
    scene_url = f"{path(project)}/{scene['id']}"
    await send(
        client,
        "PATCH",
        scene_url,
        json={"revision": 1, "brief": {"notes": "Open on the bell."}},
    )
    await send(
        client,
        "PUT",
        f"{scene_url}/draft",
        json={"revision": 0, "text": "Author's first window."},
    )
    selected = await send(
        client, "PUT", f"{scene_url}/chosen", json={"draft_revision": 1}
    )
    options = await get_options(client, project, scene["id"])
    inputs = {"approach_item_ids": options[:2]}
    estimate_free = await send(
        client,
        "POST",
        f"{scene_url}/context-preview",
        json={"tool": "scene_write", **inputs},
    )
    preparations = 0
    original_prepare = scene_generation.prepare_context

    async def counted(*args, **kwargs):
        nonlocal preparations
        preparations += 1
        return await original_prepare(*args, **kwargs)

    monkeypatch.setattr(scene_generation, "prepare_context", counted)
    run_url = await enqueue_scene(client, project, scene["id"], inputs)
    try:
        await see_progress(client, run_url, 1)
        await send(
            client,
            "PATCH",
            scene_url,
            json={"revision": 2, "brief": {"notes": "Changed during the first call."}},
        )
        first_held.set()
        progress = await see_progress(client, run_url, 2)
        assert progress == {"position": 2, "total": 2, "text": "The gate swung inward."}
        mid = await send(client, "GET", f"{scene_url}/versions")
        assert [row["origin"] for row in mid].count("generated") == 1
        [first] = [row for row in mid if row["origin"] == "generated"]
        assert first["cost_usd"] == "0.000000012"
        detail = await send(client, "GET", f"{scene_url}/versions/{first['id']}")
        assert detail["content"] == {
            "text": "The bell rang.",
            "remarks": "Invented one bell.",
        }
        assert first["title"] == "Approach 1"
        await send(
            client,
            "PUT",
            f"{scene_url}/draft",
            status=409,
            json={"revision": 0, "text": "Stale window."},
        )
        await send(
            client,
            "PUT",
            f"{scene_url}/draft",
            json={"revision": 1, "text": "Author's second window."},
        )
    finally:
        first_held.set()
        held.set()
    run = await terminal(client, run_url)
    assert run["status"] == "succeeded" and run["writing"] is None
    assert run["cost_usd"] == "0.000000024"
    history = await send(client, "GET", f"{scene_url}/versions")
    latest = next(row for row in history if row["title"] == "Approach 2")
    assert latest["stop"] == "max_tokens" and latest["cost_usd"] == first["cost_usd"]
    assert (await send(client, "GET", scene_url))["chosen_version_id"] == selected[
        "chosen_version_id"
    ]
    assert (await send(client, "GET", f"{scene_url}/draft"))[
        "text"
    ] == "Author's second window."
    a, b = adapter.requests
    assert preparations == 1
    assert a.system == b.system and a.messages[:-1] == b.messages[:-1]
    assert all(
        "Changed during the first call." not in block.content for block in b.messages
    )
    assert "Target length: 2500 characters." in a.messages[-1].content
    assert all(
        not re.search(r"<[a-z_]+>", block.content)
        for request in (a, b)
        for block in (request.system, *request.messages)
    )
    assert [i for i, block in enumerate(a.messages, 1) if block.cache] == [3, 4, 5, 8]
    assert not any(block.cache for block in adapter.planner_requests[0].messages)
    planner = adapter.planner_requests[0]
    print(
        "Invented scene planner characters:",
        len(planner.system.content)
        + sum(len(block.content) for block in planner.messages),
    )
    measured = [len(a.system.content), *(len(block.content) for block in a.messages)]
    assert len(adapter.requests) == 2
    assert measured[:9] == [
        item["characters"] for item in estimate_free["sizes"][0]["common_blocks"]
    ]
    assert measured[9] == estimate_free["sizes"][0]["per_call_characters"][0]
    # Report character counts only, never request or response text.
    print("Invented scene block lengths:", measured)
    print(
        "Invented scene wide:",
        estimate_free["sizes"][1]["common_characters"],
        estimate_free["sizes"][1]["per_call_characters"],
    )
    listing = await send(client, "GET", PREFIX.format(project_id=project))
    assert listing[0]["anchor_title"] == "At the gate"
    assert all(
        value not in caplog.text
        for value in (
            "The gate swung inward.",
            "Open on the bell.",
            "Wet wheels rattled past.",
        )
    )
    [written_action] = [row for row in listing if row["tool"] == "scene_write"]
    usage = await send(
        client, "GET", f"/api/me/usage/actions/{written_action['action_id']}"
    )
    assert [call["attempt"] for call in usage["calls"]] == [1, 2]


async def test_enqueue_refuses_long_notes_without_dispatching_or_leaving_a_run(
    app, client, configured
):
    project = configured[1]
    adapter = setup(app, configured, [])
    scene = await make_scene(client, project)
    await send(
        client,
        "PATCH",
        f"{path(project)}/{scene['id']}",
        json={"revision": 1, "brief": {"notes": "n" * 4001}},
    )
    error = await enqueue_scene(
        client, project, scene["id"], {"direction": "Begin."}, status=409
    )
    assert error["error"]["code"] == "scenes.notes_too_long"
    assert await send(client, "GET", PREFIX.format(project_id=project)) == []
    assert not adapter.requests


async def test_generated_controls_are_replaced_and_explained_in_remarks(
    app,
    client,
    configured,
):
    project = configured[1]
    setup(app, configured, [Shot("The bell rang.\fThe cart stopped.")])
    scene = await make_scene(client, project)
    run = await enqueue_scene(client, project, scene["id"], {"direction": "Begin."})
    assert (await terminal(client, run))["status"] == "succeeded"
    url = f"{path(project)}/{scene['id']}/versions"
    [row] = await send(client, "GET", url)
    version = await send(client, "GET", f"{url}/{row['id']}")
    assert version["content"] == {
        "text": "The bell rang.\ufffdThe cart stopped.",
        "remarks": app.state.messages["en"]["scenes.controls_replaced"],
    }


@pytest.mark.parametrize(
    ("case", "count", "partial"),
    [
        ("fence", 3, False),
        ("invalid", 2, True),
        ("extra", 3, True),
        ("flavours", 3, True),
        ("long", 3, True),
        ("controls", 3, True),
    ],
)
async def test_paid_approaches_keep_valid_options(
    app, client, configured, case, count, partial
):
    project = configured[1]
    fake = setup(app, configured, [])
    options = fake.options()
    match case:
        case "invalid":
            options[0]["content"]["risk"] = ""
        case "extra":
            options.append(options[0])
            options[0]["content"]["extra"] = "Ignore."
        case "flavours":
            options[0]["content"]["flavour"] = "surprise"
        case "long":
            options[0]["content"]["risk"] = "a" * 281
            options[0]["content"]["leaves_out"] = "b" * 295
        case "controls":
            options[0]["content"]["risk"] = "Rain\fand wind."
    body = json.dumps({"items": options})
    fake.planner_text = f"Here are the options.\n```json\n{body}\n```"
    scene = await make_scene(client, project)
    url = await enqueue_scene(client, project, scene["id"], {}, tool="scene_approaches")
    result = await terminal(client, url)
    assert result["status"] == "succeeded" and result["partial"] is partial
    assert len(result["items"]) == count
    assert len(fake.planner_requests) == 1
    if case == "long":
        assert len(result["items"][0]["content"]["risk"]) == 280
        assert result["error_code"] == "scenes.approaches_shortened"
    elif case == "controls":
        assert result["items"][0]["content"]["risk"] == "Rain\ufffdand wind."


@pytest.mark.parametrize("metered", [False, True])
async def test_paid_approaches_survive_project_deletion(
    app, client, configured, monkeypatch, metered
):
    owner, project, _, ai = configured
    fake = setup(app, configured, [])
    scene = await make_scene(client, project)
    arrived, release = asyncio.Event(), asyncio.Event()
    record = ai.meter.record

    async def pause(attempt):
        assert attempt.ctx.user == owner
        result = await record(attempt) if metered else None
        arrived.set()
        await release.wait()
        return result if result is not None else await record(attempt)

    monkeypatch.setattr(ai.meter, "record", pause)
    run_url = await enqueue_scene(
        client, project, scene["id"], {}, tool="scene_approaches"
    )
    task = app.state.runner._tasks[UUID(run_url.rsplit("/", 1)[1])]
    async with active_timeout(10):
        try:
            await arrived.wait()
            await send(client, "DELETE", f"/api/projects/{project}", status=204)
            if not metered:
                [action] = await send(client, "GET", "/api/me/usage/actions")
                assert action["status"] == "interrupted"
                assert (action["unknown_cost_calls"], action["unsettled_calls"]) == (
                    1,
                    0,
                )
                detail = await send(
                    client, "GET", f"/api/me/usage/actions/{action['id']}"
                )
                assert detail["unknown_cost_calls"] == 1
                assert detail["calls"][0]["status"] == "unresolved"
        finally:
            release.set()
        await asyncio.shield(task)
    await send(client, "POST", f"/api/projects/{project}/restore")
    saved = await terminal(client, run_url)
    assert saved["status"] == "interrupted"
    assert len(saved["items"]) == 3
    assert saved["known_cost_usd"] == "0.000000012"
    assert saved["unknown_cost_calls"] == 0
    assert len(fake.planner_requests) == 1


async def test_empty_and_remarks_only_variants_skip_and_keep_notes(
    app, client, configured, caplog
):
    project = configured[1]
    note = "Could not place the beat."
    fake = setup(
        app,
        configured,
        [Shot("  "), Shot(f" \t===REMARKS===\t\n{note}"), Shot("It rang.")],
    )
    scene_id = (await make_scene(client, project))["id"]
    options = await get_options(client, project, scene_id)
    url = await enqueue_scene(client, project, scene_id, {"approach_item_ids": options})
    result = await terminal(client, url)
    assert result["status"] == "succeeded" and result["partial"]
    [remark] = result["items"]
    assert remark["content"] == {"position": 2, "text": note}
    assert note not in str(result["manifest"]) and note not in caplog.text
    [version] = await send(client, "GET", f"{path(project)}/{scene_id}/versions")
    assert version["title"] == "Approach 3"
    assert len(fake.requests) == 3


async def test_both_refusal_paths_keep_arrived_text_and_continue(
    app, client, configured
):
    project = configured[1]
    one = "One bell rang. " * 16
    two = "Two bells rang. " * 15
    fake = setup(
        app,
        configured,
        [
            Shot(one, failure=ContentRefused()),
            Shot(two, stop="refusal"),
            Shot("Then the third."),
        ],
    )
    scene_id = (await make_scene(client, project))["id"]
    options = await get_options(client, project, scene_id)
    url = await enqueue_scene(client, project, scene_id, {"approach_item_ids": options})
    result = await terminal(client, url)
    assert result["status"] == "succeeded" and result["partial"]
    versions_url = f"{path(project)}/{scene_id}/versions"
    versions = await send(client, "GET", versions_url)
    assert {version["title"]: version["stop"] for version in versions} == {
        "Approach 1": "failed",
        "Approach 2": "failed",
        "Approach 3": None,
    }
    for version in versions:
        detail = await send(client, "GET", f"{versions_url}/{version['id']}")
        assert (
            detail["content"]["text"]
            == {
                "Approach 1": one,
                "Approach 2": two,
                "Approach 3": "Then the third.",
            }[version["title"]]
        )
    assert len(fake.requests) == 3


@pytest.mark.parametrize("commit_sent", [False, True])
async def test_completed_short_text_survives_store_retry(
    app, client, configured, monkeypatch, commit_sent
):
    project = configured[1]
    text = "The cart stopped."
    fake = setup(app, configured, [Shot(text)])
    original = scene_generation.project_writer
    writes = 0

    @asynccontextmanager
    async def fail_once(*args, **kwargs):
        nonlocal writes
        writes += 1
        async with original(*args, **kwargs) as resources:
            yield resources
            if writes == 1 and not commit_sent:
                raise RuntimeError("Invented temporary write failure")
        if writes == 1 and commit_sent:
            raise RuntimeError("Invented lost commit response")

    monkeypatch.setattr(scene_generation, "project_writer", fail_once)
    scene_id = (await make_scene(client, project))["id"]
    url = await enqueue_scene(client, project, scene_id, {"direction": "Begin."})
    assert (await terminal(client, url))["status"] == "succeeded"
    versions_url = f"{path(project)}/{scene_id}/versions"
    [row] = await send(client, "GET", versions_url)
    assert row["stop"] is None
    assert (await send(client, "GET", f"{versions_url}/{row['id']}"))["content"][
        "text"
    ] == text
    assert writes == 2 and len(fake.requests) == 1


async def test_project_trash_keeps_dispatched_version_on_restore(
    app, client, configured
):
    project = configured[1]
    held = asyncio.Event()
    text = ("The cart waited. " * 15).strip()
    fake = setup(app, configured, [Shot(text, pause=held)])
    scene_id = (await make_scene(client, project))["id"]
    scene_url = f"{path(project)}/{scene_id}"
    screenplay = {"format": "screenplay"}
    screenplay_draft = await send(
        client,
        "PUT",
        f"{scene_url}/draft",
        params=screenplay,
        json={"revision": 0, "text": "Screenplay draft."},
    )
    screenplay_version = await send(
        client,
        "POST",
        f"{scene_url}/versions",
        status=201,
        params=screenplay,
        json={"draft_revision": screenplay_draft["revision"]},
    )
    url = await enqueue_scene(client, project, scene_id, {"direction": "Begin."})
    task = app.state.runner._tasks[UUID(url.rsplit("/", 1)[1])]
    project_url = f"/api/projects/{project}"
    try:
        await see_progress(client, url, 1)
        await send(client, "DELETE", project_url, status=204)
        await send(client, "GET", url, status=404)
        with pytest.raises(asyncio.CancelledError):
            async with active_timeout(10):
                await asyncio.shield(task)
    finally:
        held.set()
    await send(client, "POST", f"{project_url}/restore")
    result = await terminal(client, url)
    assert result["status"] == "interrupted" and result["partial"]
    assert result["cost_usd"] is None
    assert result["known_cost_usd"] == "0.000000007"
    versions_url = f"{path(project)}/{scene_id}/versions"
    [row] = await send(client, "GET", versions_url)
    assert row["stop"] == "interrupted"
    assert (await send(client, "GET", f"{versions_url}/{row['id']}"))["content"][
        "text"
    ] == text
    assert row["format"] == "prose"
    assert await send(client, "GET", versions_url, params=screenplay) == [
        screenplay_version
    ]
    assert (
        await send(client, "GET", f"{scene_url}/draft", params=screenplay)
        == screenplay_draft
    )
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "fragment", ["=", "===", "===REM", "===REMARKS===", " \t===REM"]
)
def test_poll_hides_a_partial_delimiter(fragment):
    assert (
        scene_generation.chunkwise_preview(f"First line.\r\n{fragment}")
        == "First line.\r\n"
    )


@pytest.mark.parametrize("oversized", [False, True])
async def test_writer_keeps_second_body_and_remarks_with_padded_delimiters(
    app, client, configured, oversized
):
    project = configured[1]
    first = "The bell. " * (4001 if oversized else 1)
    second = "The gate opened. " * 25
    held = asyncio.Event()
    setup(
        app,
        configured,
        [
            Shot(
                f"{first}\n \t===REM",
                pause=held,
                tail=f"ARKS=== \r\n{second}\n\t===REMARKS=== \nNote after the prose.",
            )
        ],
    )
    scene_id = (await make_scene(client, project))["id"]
    url = await enqueue_scene(client, project, scene_id, {"direction": "Begin."})
    task = app.state.runner._tasks[UUID(url.rsplit("/", 1)[1])]
    try:
        progress = await see_progress(client, url, 1)
        assert "===REM" not in progress["text"]
    finally:
        held.set()
    await task
    assert (await send(client, "GET", url))["status"] == "succeeded"
    versions_url = f"{path(project)}/{scene_id}/versions"
    [row] = await send(client, "GET", versions_url)
    version = await send(client, "GET", f"{versions_url}/{row['id']}")
    assert version["content"]["text"] == (
        first[:30_000] if oversized else f"{first}\n{second}"
    )
    assert version["content"]["remarks"].splitlines() == [
        "Note after the prose.",
        app.state.messages["en"]["scenes.extra_remarks_delimiter"],
    ]
    assert row["stop"] == ("max_tokens" if oversized else None)


@pytest.mark.parametrize("ending", ["cancelled", "interrupted", "broken", "short"])
async def test_incomplete_stream_stops_and_records_partial(
    app, client, configured, ending
):
    project = configured[1]
    held = asyncio.Event()
    text = "Rain fell. " * (4 if ending == "short" else 24)
    error = ProviderUnavailable() if ending in ("broken", "short") else None
    adapter = setup(app, configured, [Shot(text, failure=error, pause=held)])
    scene = await make_scene(client, project)
    run_url = await enqueue_scene(
        client, project, scene["id"], {"direction": "Start on the road."}
    )
    try:
        await see_progress(client, run_url, 1)
        if ending == "cancelled":
            await send(client, "POST", f"{run_url}/cancel")
        elif ending == "interrupted":
            await app.state.runner.shutdown()
        else:
            held.set()
        run = await terminal(client, run_url)
    finally:
        held.set()
    assert run["status"] == {"broken": "succeeded", "short": "failed"}.get(
        ending, ending
    )
    assert run["partial"] is (ending != "short")
    assert run["cost_usd"] is None and run["unknown_cost_calls"] == 1
    assert run["known_cost_usd"] == "0.000000007"
    assert len(adapter.requests) == 1
    version_url = f"{path(project)}/{scene['id']}/versions"
    rows = await send(client, "GET", version_url)
    if ending == "short":
        assert not rows
    else:
        [row] = rows
        assert row["stop"] == ("failed" if ending == "broken" else ending)
        assert row["cost_usd"] is None and row["known_cost_usd"] == "0.000000007"
        assert row["unknown_cost_calls"] == 1
        assert (await send(client, "GET", f"{version_url}/{row['id']}"))["content"][
            "text"
        ] == text


async def test_refusal_skips_one_call_and_deleted_scene_keeps_next(
    app, client, configured
):
    project = configured[1]
    held = asyncio.Event()
    adapter = setup(
        app,
        configured,
        [
            Shot("", failure=ContentRefused()),
            Shot("A route through the orchard.", pause=held),
        ],
    )
    scene = await make_scene(client, project)
    scene_url = f"{path(project)}/{scene['id']}"
    options = await get_options(client, project, scene["id"])
    run_url = await enqueue_scene(
        client, project, scene["id"], {"approach_item_ids": options[:2]}
    )
    try:
        await see_progress(client, run_url, 2)
        assert await send(client, "DELETE", scene_url, params={"revision": 1}) == {
            "layout_changes": []
        }
    finally:
        held.set()
    result = await terminal(client, run_url)
    assert result["status"] == "succeeded" and result["partial"]
    assert len(adapter.requests) == 2
    [row] = await send(client, "GET", f"{scene_url}/versions", params={"deleted": True})
    assert row["title"] == "Approach 2"


async def test_unknown_outcome_stops_the_run_before_the_next_variant(
    app, client, configured
):
    project = configured[1]
    text = "The rain kept falling. " * 12
    adapter = setup(
        app,
        configured,
        [
            Shot(text, failure=OutcomeUnknown()),
            Shot("This variant must not start."),
        ],
    )
    scene = await make_scene(client, project)
    options = await get_options(client, project, scene["id"])
    run = await enqueue_scene(
        client, project, scene["id"], {"approach_item_ids": options[:2]}
    )
    result = await terminal(client, run)
    assert result["status"] == "succeeded" and result["partial"]
    assert result["error_code"] == "ai.outcome_unknown"
    assert result["cost_usd"] is None and result["unknown_cost_calls"] == 1
    assert len(adapter.requests) == 1
    url = f"{path(project)}/{scene['id']}/versions"
    [saved] = await send(client, "GET", url)
    assert saved["stop"] == "failed" and saved["cost_usd"] is None
    assert (await send(client, "GET", f"{url}/{saved['id']}"))["content"][
        "text"
    ] == text


@pytest.mark.parametrize("legacy", [False, True])
async def test_restart_never_replays_committed_queued_run(
    app, client, configured, legacy
):
    owner, project, _, ai = configured
    adapter = setup(app, configured, [])
    scene = await make_scene(client, project)
    async with writer(app, configured) as (session, model):
        active_scene = await SceneStore(session, model).create(
            ScenePlan(title="Restart")
        )
        version, active_run, _ = await generated(
            session, model, active_scene, text="The finished first version."
        )
        call = await calls(session, owner).get(version.call_id)
    async with ai.meter.write.begin() as session:
        if legacy:
            pending = PendingAttempt(
                number=2,
                provider=call.provider,
                model=call.model,
                credential_id=call.credential_id,
                streamed=True,
                started_at=call.created_at,
            )
            await project_runs(session, owner, project).update(
                active_run.id,
                manifest={
                    **active_run.manifest,
                    "pending_attempt": pending.model_dump(mode="json"),
                },
            )
        else:
            await pending_calls(session, owner).create(
                action_id=active_run.action_id,
                project_id=project,
                attempt=2,
                provider=call.provider,
                model=call.model,
                credential_id=call.credential_id,
                role=call.role,
                streamed=True,
            )
        orphan = await create_run(
            session,
            owner,
            project,
            RunCreate(
                tool="scene_write",
                anchor={"scene_id": scene["id"]},
                input={"direction": "Begin."},
            ),
        )
    async with ai.meter.write.begin() as session:
        await recover_pending_calls(session, payers=ai.meter.payers)
        await interrupt_stale_runs(session, payers=ai.meter.payers)
        await recover_pending_calls(session, payers=ai.meter.payers)
        await interrupt_stale_runs(session, payers=ai.meter.payers)
    result = await terminal(client, f"{PREFIX.format(project_id=project)}/{orphan.id}")
    assert result["status"] == "interrupted"
    active = await terminal(
        client, f"{PREFIX.format(project_id=project)}/{active_run.id}"
    )
    assert active["status"] == "interrupted"
    assert active["cost_usd"] is None and active["known_cost_usd"] == "0.0000002"
    assert active["unknown_cost_calls"] == 1
    saved = await send(
        client, "GET", f"{path(project)}/{active_scene.id}/versions/{version.id}"
    )
    assert saved["content"]["text"] == "The finished first version."
    assert adapter.requests == []


async def test_other_owner_cannot_enqueue_for_or_poll_scene(
    app, client, configured, account_factory
):
    project = configured[1]
    setup(app, configured, [])
    scene = await make_scene(client, project)
    run_url = await enqueue_scene(
        client, project, scene["id"], {}, tool="scene_approaches"
    )
    other = await account_factory()
    client.cookies.clear()
    await login(client, other.email)
    await enqueue_scene(
        client, project, scene["id"], {"direction": "Begin."}, status=404
    )
    await send(client, "GET", run_url, status=404)
    await send(client, "POST", f"{run_url}/cancel", status=404)


async def test_another_active_run_can_finish_and_its_spend_counts_before_the_next_call(
    app, client, configured
):
    owner, project, _, ai = configured
    first_wait, second_wait = asyncio.Event(), asyncio.Event()
    adapter = setup(
        app,
        configured,
        [
            Shot("First run at the gate.", pause=first_wait),
            Shot("Second run at the gate.", pause=second_wait),
        ],
    )
    scene = await make_scene(client, project, placed=True)
    options = await get_options(client, project, scene["id"])
    async with ai.meter.write.begin() as session:
        repository = CredentialRepository(session, owner)
        [credential] = await repository.list()
        # Planning has already spent 12 nano-USD. Allow both first calls to start.
        await repository.update(credential.id, monthly_cap_nusd=24)
    first = await enqueue_scene(
        client, project, scene["id"], {"approach_item_ids": options[:2]}
    )
    try:
        await see_progress(client, first, 1)
        second = await enqueue_scene(
            client, project, scene["id"], {"direction": "At the gate."}
        )
        await see_progress(client, second, 1)
        rejected = await enqueue_scene(
            client, project, scene["id"], {"direction": "At the bridge."}, status=429
        )
        assert rejected["error"]["code"] == "assist.too_many_runs"
        second_wait.set()
        assert (await terminal(client, second))["cost_usd"] == "0.000000012"
        assert (await send(client, "GET", first))["writing"][
            "text"
        ] == "First run at the gate."
        preview = await send(
            client,
            "POST",
            f"{path(project)}/{scene['id']}/context-preview",
            json={"tool": "scene_write", "direction": "Begin."},
        )
        assert preview["known_cost_usd"] == "0.000000024"
    finally:
        first_wait.set()
        second_wait.set()
    stored = await terminal(client, first)
    assert stored["status"] == "succeeded" and stored["partial"]
    assert stored["cost_usd"] == "0.000000012"
    assert stored["error_code"] == "ai.no_usable_credentials"
    assert len(adapter.requests) == 2


async def test_cancel_while_metering_keeps_the_attempt_and_text(
    app, client, configured, monkeypatch
):
    project, ai = configured[1], configured[3]
    text = "The stone bridge shook. " * 10
    setup(app, configured, [Shot(text)])
    started, release = asyncio.Event(), asyncio.Event()
    actual_record = ai.meter.record

    async def gated_record(attempt):
        started.set()
        await release.wait()
        return await actual_record(attempt)

    monkeypatch.setattr(ai.meter, "record", gated_record)
    scene = await make_scene(client, project)
    url = await enqueue_scene(
        client, project, scene["id"], {"direction": "At the bridge."}
    )
    run_id = UUID(url.rsplit("/", 1)[-1])
    async with active_timeout(10):
        await started.wait()
        cancellation = asyncio.create_task(app.state.runner.cancel(run_id))
        asyncio.get_running_loop().call_soon(release.set)
        await cancellation
    run = await terminal(client, url)
    assert run["status"] == "cancelled" and run["partial"]
    assert run["cost_usd"] == "0.000000012" and run["unknown_cost_calls"] == 0
    [version] = await send(client, "GET", f"{path(project)}/{scene['id']}/versions")
    assert version["cost_usd"] == run["cost_usd"]
    assert version["char_count"] == len(text)
