import asyncio
import re
from uuid import UUID, uuid4

import pytest

from app.ai.catalogue import Candidate, Catalogue
from app.ai.errors import ContentRefused, OutcomeUnknown
from app.core.config import SERVER_DIR
from app.services.output_data import LayoutMark, ScreenplayLayoutSettings
from app.services.output_layouts import OutputLayouts
from app.services.screenplay_reader import read_screenplay
from tests.async_wait import wait_with_active_timeout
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
from tests.isolation.test_scenes import writer
from tests.test_identities import login


def test_reader_classifies_without_discarding_any_line():
    text = (
        "场景：河边　夜　外\r\n△ 下雨。\n"
        "墙上贴着：明日封江\n程禾：（轻声）灯还亮着。\r\n"
        "客人：我们等一等。\n不认识的很长的名字：也许是动作。\n"
        "【切至河面】\n\n最后一行没有换行"
    )
    reading = read_screenplay(text, ["程禾"])
    assert "".join(line.raw for line in reading.lines) == text
    assert [line.kind for line in reading.lines] == [
        "scene",
        "action",
        "action",
        "speech",
        "speech",
        "action",
        "transition",
        "action",
        "action",
    ]
    assert reading.doubtful_lines == (3, 5, 6)
    assert reading.lines[3].speaker == "程禾"
    assert reading.lines[3].aside == "轻声"
    assert reading.lines[3].words == "灯还亮着。"
    assert not read_screenplay("").lines


def test_reader_preserves_directions_before_and_after_the_colon():
    text = (
        "船工（低声）：等等。\r\n客人(V.O.)：那年。\n"
        "船工：（看向门口）来了。\n船工（语气:平静）：走。"
    )
    reading = read_screenplay(text, ["船工", "客人"])
    assert reading.doubtful_lines == ()
    assert [line.kind for line in reading.lines] == ["speech"] * 4
    assert [line.aside for line in reading.lines] == [
        "低声",
        "V.O.",
        "看向门口",
        "语气:平静",
    ]
    assert [line.words for line in reading.lines] == [
        "等等。",
        "那年。",
        "来了。",
        "走。",
    ]
    assert "".join(line.raw for line in reading.lines) == text
    assert read_screenplay(
        "△ 河面\u2028仍在下雨。\n未知的很长名字：谁？"
    ).doubtful_lines == (2,)


@pytest.mark.parametrize(
    "cue", ["画外音", "旁白", "内心独白", "V.O.", "VO", "O.S.", "OS"]
)
def test_reader_recognizes_voice_over_cues_in_directions(cue):
    plain, combined = read_screenplay(
        f"船工（{cue}）：还有路。\n船工（低声，{cue}）：看那边。", ["船工"]
    ).lines
    assert plain.voice_over and combined.voice_over


def test_screenplay_prompts_match_the_appendix():
    design = (SERVER_DIR.parent / "docs/design/text-outputs.md").read_text(
        encoding="utf-8"
    )
    for name in ("_screenwriter.md", "screenplay_adapt.md"):
        snippet = re.search(
            rf"`{re.escape(name)}`\*\*[^\n]*\n```\n(.*?)\n```", design, re.S
        )
        assert snippet is not None
        assert (SERVER_DIR / "app/prompts" / name).read_text(
            encoding="utf-8"
        ) == snippet[1] + "\n"


async def choose_prose(client, url, text):
    draft = await send(client, "GET", f"{url}/draft")
    stored = await send(
        client,
        "PUT",
        f"{url}/draft",
        json={"revision": draft["revision"], "text": text},
    )
    chosen = await send(
        client, "PUT", f"{url}/chosen", json={"draft_revision": stored["revision"]}
    )
    return chosen["chosen_version_id"]


async def with_prose(client, project, text):
    scene = await make_scene(client, project, placed=True)
    url = f"{path(project)}/{scene['id']}"
    return scene["id"], url, await choose_prose(client, url, text)


def adaptation_body(ids, **options):
    return {"tool": "screenplay_adapt", "anchor": {"scene_ids": ids}, **options}


async def adapt(client, project, ids, **options):
    endpoint = PREFIX.format(project_id=project)
    response = await send(
        client, "POST", endpoint, status=202, json=adaptation_body(ids, **options)
    )
    return f"{endpoint}/{response['id']}"


async def versions(client, url):
    return await send(client, "GET", f"{url}/versions", params={"format": "screenplay"})


async def test_handwritten_screenplay_tracks_prose_from_when_it_was_chosen(
    client, configured
):
    project = configured[1]
    scene_id, url, source = await with_prose(client, project, "A light burned.")
    await send(
        client,
        "POST",
        f"/api/projects/{project}/entities",
        status=201,
        json={"kind": "character", "name": "苇青", "aliases": ["阿苇"]},
    )
    await send(
        client,
        "PUT",
        f"{url}/draft",
        params={"format": "screenplay"},
        json={
            "revision": 0,
            "text": "场景：站台　夜　外\n阿苇 (低声): 灯还亮。\n墙上写着：等候。",
        },
    )
    route = f"{url}/adaptations/screenplay"
    choice = await send(client, "PUT", f"{route}/chosen", json={"draft_revision": 1})
    assert choice["source_version_id"] is None and choice["status"] == "adapted"
    assert choice["checked_version_id"] == source
    assert choice["checked_explicitly"] is False
    assert choice["doubtful_lines"] == [3]
    await choose_prose(client, url, "The light went out.")
    assert (await send(client, "GET", route))["status"] == "prose_changed"
    output = f"/api/projects/{project}/outputs/screenplay"
    report = await send(client, "GET", f"{output}/report")
    assert report["prose_changed"] == [scene_id]
    assert report["doubtful_lines"] == [{"scene_id": scene_id, "lines": [3]}]
    assert "等候" not in str(report)
    exported = await client.get(f"{output}/export", params={"format": "txt"})
    assert exported.status_code == 200
    assert "人物：苇青" in exported.text
    assert "阿苇（低声）：灯还亮。" in exported.text
    assert "墙上写着：等候。" in exported.text
    assert "The light went out." not in exported.text


async def test_adaptation_quotes_output_room_and_requires_explicit_permission_to_skip(
    app, client, configured
):
    _, project, _, ai = configured
    long, long_url, source = await with_prose(client, project, "灯" * 12_000)
    short, short_url, _ = await with_prose(client, project, "The bell rings.")
    fake = setup(
        app,
        configured,
        [Shot("△ The bell rings."), Shot("△ 灯亮了。", stop="max_tokens")],
    )
    endpoint = PREFIX.format(project_id=project)
    issue = {
        "scene_id": long,
        "source_version_id": source,
        "length": 12_000,
        "limit": 3995,
        "needed_output_tokens": 22_600,
    }
    for route, body in (
        (endpoint + "/screenplay-preview", {"scene_ids": [long]}),
        (endpoint, adaptation_body([long])),
    ):
        error = (await send(client, "POST", route, status=409, json=body))["error"]
        assert error["code"] == "scenes.adaptation_no_room"
        assert error["params"]["no_room"] == [issue]
    mixed = await send(
        client,
        "POST",
        endpoint + "/screenplay-preview",
        json={"scene_ids": [long, short]},
    )
    assert mixed["calls"] == 1 and mixed["no_room"] == [issue]
    assert mixed["scenes"][0]["output_cap_tokens"] == 1027
    rejected = await send(
        client, "POST", endpoint, status=409, json=adaptation_body([long, short])
    )
    token = rejected["error"]["params"]["confirmation"]
    for ids, opts in (([long, short], {}), ([short, long], {"skip_no_room": True})):
        await send(
            client,
            "POST",
            endpoint,
            status=409,
            json=adaptation_body(ids, budget_confirmation=token, **opts),
        )
    assert not fake.requests and await send(client, "GET", endpoint) == []

    run = await adapt(
        client, project, [long, short], budget_confirmation=token, skip_no_room=True
    )
    assert (await terminal(client, run))["anchor"]["skipped_scene_ids"] == [long]
    assert (
        await versions(client, long_url) == []
        and len(await versions(client, short_url)) == 1
    )
    assert fake.requests[0].max_tokens == fake.requests[0].needs_output_tokens == 1027

    ai.catalogue = Catalogue(
        tiers=ai.catalogue.tiers,
        roles={
            "screenplay.writer": {
                "text.strong": (Candidate(provider="anthropic", model="ample"),)
            }
        },
        output_limits={"anthropic": {"ample": 32_000}},
    )
    # Remove the measurement from the first call to exercise the default rate.
    await send(client, "DELETE", run, status=204)
    preview = await send(
        client, "POST", endpoint + "/screenplay-preview", json={"scene_ids": [long]}
    )
    assert preview["output_cap_tokens"] == 22_600
    result = await terminal(client, await adapt(client, project, [long]))
    assert result["status"] == "succeeded" and result["partial"]
    assert fake.models == ["sample", "ample"] and fake.requests[1].max_tokens == 22_600
    [script] = await versions(client, long_url)
    detail = await send(
        client,
        "GET",
        f"{long_url}/versions/{script['id']}",
        params={"format": "screenplay"},
    )
    assert (
        script["stop"] == "max_tokens"
        and "output limit" in detail["content"]["remarks"]
    )


async def test_batch_skips_deleted_scenes_and_erased_prose_before_dispatch(
    app, client, configured
):
    project = configured[1]
    first, _, _ = await with_prose(client, project, "A bell rings.")
    erased, erased_url, source = await with_prose(
        client, project, "Erase this invented source."
    )
    deleted, deleted_url, _ = await with_prose(
        client, project, "Trash this invented scene."
    )
    last, last_url, _ = await with_prose(client, project, "Rain stops.")
    held = asyncio.Event()
    fake = setup(
        app, configured, [Shot("△ A bell rings.", pause=held), Shot("△ Rain stops.")]
    )
    run = await adapt(client, project, [first, erased, deleted, last])
    try:
        await see_progress(client, run, 1)
        await choose_prose(client, erased_url, "Replacement prose.")
        await send(client, "DELETE", f"{erased_url}/versions/{source}", status=204)
        scene = await send(client, "GET", deleted_url)
        await send(
            client, "DELETE", deleted_url, params={"revision": scene["revision"]}
        )
    finally:
        held.set()
    result = await terminal(client, run)
    assert result["status"] == "succeeded" and result["partial"]
    assert len(fake.requests) == 2 and result["cost_usd"] == "0.000000024"
    assert not await versions(client, erased_url)
    assert len(await versions(client, last_url)) == 1
    assert not await send(
        client,
        "GET",
        f"{deleted_url}/versions",
        params={"deleted": True, "format": "screenplay"},
    )
    assert [entry["outcome"] for entry in result["scene_outcomes"]] == [
        "saved",
        "unavailable",
        "unavailable",
        "saved",
    ]


async def test_batch_skips_a_scene_when_its_previous_screenplay_is_erased(
    app, client, configured
):
    project = configured[1]
    first, _, _ = await with_prose(client, project, "A bell rang.")
    second, second_url, _ = await with_prose(client, project, "A gate opened.")
    third, third_url, _ = await with_prose(client, project, "Rain stopped.")
    await send(
        client,
        "PUT",
        f"{second_url}/draft",
        params={"format": "screenplay"},
        json={"revision": 0, "text": "△ Earlier invented text."},
    )
    choice = f"{second_url}/adaptations/screenplay/chosen"
    chosen = await send(client, "PUT", choice, json={"draft_revision": 1})
    held = asyncio.Event()
    fake = setup(
        app,
        configured,
        [Shot("△ The bell rang.", pause=held), Shot("△ The gate opened.")],
    )
    run = await adapt(client, project, [first, second, third])
    try:
        await see_progress(client, run, 1)
        await send(client, "DELETE", choice)
        await send(
            client,
            "DELETE",
            f"{second_url}/versions/{chosen['chosen_version_id']}",
            status=204,
            params={"format": "screenplay"},
        )
    finally:
        held.set()
    result = await terminal(client, run)
    assert result["status"] == "succeeded" and result["partial"]
    assert len(fake.requests) == 2
    assert not await versions(client, third_url)
    assert [entry["outcome"] for entry in result["scene_outcomes"]] == [
        "saved",
        "saved",
        "unavailable",
    ]
    [version] = await versions(client, second_url)
    assert result["scene_outcomes"][1]["version_id"] == version["id"]


async def test_screenplay_revision_uses_the_screenwriter_model_output_limit(
    app, client, configured
):
    _, project, _, ai = configured
    fake = setup(app, configured, [Shot("△ 灯熄了。")])
    scene_id = (await make_scene(client, project))["id"]
    url = f"{path(project)}/{scene_id}"
    await send(
        client,
        "PUT",
        f"{url}/draft",
        params={"format": "screenplay"},
        json={"revision": 0, "text": "灯" * 5000},
    )
    inputs = {
        "format": "screenplay",
        "draft_revision": 1,
        "instruction": "改一个动作。",
    }
    rejected = await enqueue_scene(
        client, project, scene_id, inputs, tool="scene_revise", status=409
    )
    assert rejected["error"]["code"] == "scenes.revise_no_room"
    assert not fake.requests and await versions(client, url) == []

    ai.catalogue = Catalogue(
        tiers=ai.catalogue.tiers,
        roles={
            "screenplay.writer": {
                "text.strong": (Candidate(provider="anthropic", model="ample"),)
            }
        },
        output_limits={"anthropic": {"ample": 16_000}},
    )
    preview = await send(
        client,
        "POST",
        f"{url}/context-preview",
        json={"tool": "scene_revise", **inputs},
    )
    assert preview["output_cap_tokens"] == 10_000
    run = await enqueue_scene(client, project, scene_id, inputs, tool="scene_revise")
    assert (await terminal(client, run))["status"] == "succeeded"
    assert fake.models == ["ample"] and fake.requests[0].max_tokens == 10_000
    assert len(await versions(client, url)) == 2
    assert await send(client, "GET", f"{url}/versions") == []


async def test_batch_captures_source_and_public_people_without_overwriting_drafts(
    app, client, configured, caplog
):
    project = configured[1]
    card_url = f"/api/projects/{project}/entities"
    await send(
        client,
        "POST",
        card_url,
        status=201,
        json={
            "name": "程禾",
            "aliases": ["小程"],
            "kind": "character",
            "data": {
                "persona": {"role": "守桥人"},
                "true_self": {"identity": "Secret invented marker"},
            },
        },
    )
    first, first_url, first_source = await with_prose(
        client, project, "小程说：灯还亮着。"
    )
    await send(
        client,
        "POST",
        card_url,
        status=201,
        json={
            "name": "雨约",
            "aliases": ["Hidden lore alias"],
            "kind": "lore",
            "secret": True,
            "provenance": "invented",
            "data": {"content": "An invented note."},
        },
    )
    second, second_url, second_source = await with_prose(
        client, project, "按雨约等着，雨还没停。"
    )
    held = asyncio.Event()
    one = "场景：河边　夜　外\n程禾：灯还亮着。"
    fake = setup(
        app,
        configured,
        [
            Shot(one + "\n===REMARKS===\nA paid note.", pause=held),
            Shot("△ 雨没停。"),
            Shot("△ 她看看风灯。"),
        ],
    )
    screenplay_draft = await send(
        client,
        "PUT",
        f"{first_url}/draft",
        params={"format": "screenplay"},
        json={"revision": 0, "text": "△ 留着这句话。"},
    )
    preview = await send(
        client,
        "POST",
        PREFIX.format(project_id=project) + "/screenplay-preview",
        json={"scene_ids": [first, second]},
    )
    assert preview["calls"] == 2 and not fake.requests
    assert [scene["source_version_id"] for scene in preview["scenes"]] == [
        first_source,
        second_source,
    ]
    run = await adapt(client, project, [first, second])
    try:
        progress = await see_progress(client, run, 1)
        assert progress["scene_id"] == first
        new_source = await choose_prose(client, second_url, "风比先前大了。")
    finally:
        held.set()
    result = await terminal(client, run)
    assert result["status"] == "succeeded"
    assert result["cost_usd"] == "0.000000024"
    [first_version] = await versions(client, first_url)
    [second_version] = await versions(client, second_url)
    assert [row["cost_usd"] for row in result["scene_outcomes"]] == [
        "0.000000012",
        "0.000000012",
    ]
    assert (await send(client, "GET", f"{first_url}/adaptations/screenplay"))[
        "new_version_id"
    ] == first_version["id"]
    assert set(
        (
            await send(
                client, "GET", f"/api/projects/{project}/outputs/screenplay/report"
            )
        )["unselected_adaptations"]
    ) == {first, second}
    assert first_version["source_version_id"] == first_source
    assert second_version["source_version_id"] == second_source
    assert first_version["cost_usd"] == second_version["cost_usd"] == "0.000000012"
    assert (
        await send(client, "GET", f"{first_url}/draft", params={"format": "screenplay"})
    ) == screenplay_draft
    assert (await send(client, "GET", f"{first_url}/draft"))[
        "text"
    ] == "小程说：灯还亮着。"
    first_request = fake.requests[0]
    wire = "\n".join(message.content for message in first_request.messages)
    assert "小程" in wire and "守桥人" in wire
    assert (
        "Secret invented marker" not in wire
        and "Secret invented marker" not in caplog.text
    )
    assert all(not message.cache for message in first_request.messages)
    assert "Hidden lore alias" not in "\n".join(
        message.content for message in fake.requests[1].messages
    )
    assert preview["scenes"][0]["input_characters"] == 2677
    assert preview["scenes"][0]["input_characters"] == (
        len(first_request.system_block().content)
        + sum(len(message.content) for message in first_request.messages)
    )
    measured = await send(
        client,
        "POST",
        PREFIX.format(project_id=project) + "/screenplay-preview",
        json={"scene_ids": [first, second]},
    )
    assert measured["estimate"]["measured_calls"] == 2
    assert all(entry["known_cost_usd"] == "0.000000012" for entry in measured["scenes"])
    detail = await send(
        client,
        "GET",
        f"{first_url}/versions/{first_version['id']}",
        params={"format": "screenplay"},
    )
    assert detail["content"] == {"text": one, "remarks": "A paid note."}
    await send(client, "GET", f"{first_url}/versions/{first_version['id']}", status=404)

    adaptation = f"{second_url}/adaptations/screenplay"
    chosen = await send(
        client, "PUT", f"{adaptation}/chosen", json={"version_id": second_version["id"]}
    )
    assert (
        chosen["status"] == "prose_changed" and chosen["prose_version_id"] == new_source
    )
    marked = await send(
        client,
        "POST",
        f"{adaptation}/checked",
        json={
            "prose_version_id": new_source,
            "screenplay_version_id": second_version["id"],
        },
    )
    assert marked["status"] == "adapted" and marked["checked_version_id"] == new_source
    assert marked["checked_explicitly"] is True
    await choose_prose(client, second_url, "河上亮了一盏灯。")
    assert (await send(client, "GET", adaptation))["status"] == "prose_changed"
    await send(
        client,
        "POST",
        f"{adaptation}/checked",
        status=409,
        json={
            "prose_version_id": new_source,
            "screenplay_version_id": second_version["id"],
        },
    )
    await send(
        client,
        "PUT",
        f"{adaptation}/chosen",
        status=404,
        json={"version_id": new_source},
    )
    await send(
        client,
        "PUT",
        f"{second_url}/chosen",
        status=404,
        json={"version_id": second_version["id"]},
    )
    rewrite = await enqueue_scene(
        client,
        project,
        second,
        {
            "base_version_id": second_version["id"],
            "format": "screenplay",
            "instruction": "改一个动作。",
        },
        tool="scene_revise",
    )
    assert (await terminal(client, rewrite))["status"] == "succeeded"
    changes = await versions(client, second_url)
    [changed] = [
        version for version in changes if version["id"] != second_version["id"]
    ]
    assert changed["source_version_id"] == second_source and changed["parent_ids"] == [
        second_version["id"]
    ]


@pytest.mark.parametrize("skip", [False, True])
async def test_one_batch_budget_question_and_per_scene_costs(
    app, client, configured, skip
):
    project = configured[1]
    first, first_url, _ = await with_prose(client, project, "At the gate.")
    second, second_url, _ = await with_prose(client, project, "Past the bridge.")
    fake = setup(app, configured, [Shot("△ First.") for _ in range(3)])
    assert (await terminal(client, await adapt(client, project, [first])))[
        "status"
    ] == "succeeded"
    await set_budget(client, project, "0.000000012")
    prefix = PREFIX.format(project_id=project)
    declined = await send(
        client, "POST", prefix, status=409, json=adaptation_body([first, second])
    )
    [question] = declined["error"]["params"]["scenes"]
    assert question["scene_id"] == first
    assert question["known_cost_usd"] == question["budget_usd"] == "0.000000012"
    assert question["new_budget_usd"] == "0.000000024"
    assert len(fake.requests) == 1
    token = declined["error"]["params"]["confirmation"]
    run = await adapt(
        client,
        project,
        [first, second],
        budget_confirmation=token,
        skip_over_budget=skip,
    )
    result = await terminal(client, run)
    assert result["status"] == "succeeded"
    assert result["anchor"]["skipped_scene_ids"] == ([first] if skip else [])
    assert len(fake.requests) == (2 if skip else 3)
    duplicate = await send(
        client,
        "POST",
        prefix,
        status=409,
        json=adaptation_body(
            [first, second],
            budget_confirmation=token,
            skip_over_budget=skip,
        ),
    )
    assert duplicate["error"]["params"]["run_id"] == result["id"]
    await send(client, "DELETE", run, status=204)
    first_preview = await send(
        client,
        "POST",
        f"{first_url}/context-preview",
        json={"tool": "scene_approaches"},
    )
    second_preview = await send(
        client,
        "POST",
        f"{second_url}/context-preview",
        json={"tool": "scene_approaches"},
    )
    assert first_preview["known_cost_usd"] == ("0.000000012" if skip else "0.000000024")
    assert second_preview["known_cost_usd"] == "0.000000012"


async def test_batch_keeps_paid_partial_and_refusal_and_never_replays(
    app, client, configured
):
    project = configured[1]
    scenes = [await with_prose(client, project, "A bell rang.") for _ in range(4)]
    fake = setup(
        app,
        configured,
        [
            Shot("△ One." * 35, failure=ContentRefused()),
            Shot("===REMARKS===\nThere was no visible action."),
            Shot("△ Three." * 35, failure=OutcomeUnknown()),
            Shot("This call must not start."),
        ],
    )
    run = await adapt(client, project, [scene[0] for scene in scenes])
    result = await terminal(client, run)
    assert result["status"] == "succeeded" and result["partial"]
    assert result["cost_usd"] is None and result["unknown_cost_calls"] == 2
    assert len(fake.requests) == 3
    assert (await versions(client, scenes[0][1]))[0]["stop"] == "failed"
    assert not await versions(client, scenes[1][1])
    assert (await versions(client, scenes[2][1]))[0]["stop"] == "failed"
    assert not await versions(client, scenes[3][1])
    assert [entry["outcome"] for entry in result["scene_outcomes"]] == [
        "unfinished",
        "empty",
        "failed",
        "not_started",
    ]
    assert result["items"][0]["content"] == {
        "position": 2,
        "scene_id": scenes[1][0],
        "text": "There was no visible action.",
    }


async def test_erasing_one_scene_in_a_batch_keeps_other_answers(
    app, client, configured
):
    project = configured[1]
    first, first_url, _ = await with_prose(client, project, "Prose at the bridge.")
    second, second_url, _ = await with_prose(client, project, "Prose at the inn.")
    third, third_url, _ = await with_prose(client, project, "Prose on the road.")
    prior_script = "Omit this opening. " + "A" * 1500
    paid_text = "An invented action."
    held = asyncio.Event()
    fake = setup(
        app,
        configured,
        [
            Shot(prior_script),
            Shot("Erased scene's paid answer.", pause=held),
            Shot(paid_text),
        ],
    )
    assert (await terminal(client, await adapt(client, project, [first])))[
        "status"
    ] == ("succeeded")
    [prior] = await versions(client, first_url)
    await send(
        client,
        "PUT",
        f"{first_url}/adaptations/screenplay/chosen",
        json={"version_id": prior["id"]},
    )
    run = await adapt(client, project, [second, third])
    try:
        assert (await see_progress(client, run, 1))["scene_id"] == second
        preceding = next(
            part.content
            for part in fake.requests[1].messages
            if part.content.startswith("BEFORE")
        )
        assert "Omit this opening" not in preceding and "A" * 1500 in preceding
        second_scene = await send(client, "GET", second_url)
        await send(
            client, "DELETE", second_url, params={"revision": second_scene["revision"]}
        )
        deleted = await send(client, "GET", second_url, params={"deleted": True})
        await send(
            client,
            "POST",
            f"{second_url}/erase",
            status=204,
            json={"revision": deleted["revision"]},
        )
        running = await send(client, "GET", run)
        assert "Erased scene's paid answer." not in str(running)
    finally:
        held.set()
    closed = await terminal(client, run)
    assert closed["status"] == "succeeded" and closed["partial"]
    assert len(fake.requests) == 3
    [third_version] = await versions(client, third_url)
    detail = await send(
        client,
        "GET",
        f"{third_url}/versions/{third_version['id']}",
        params={"format": "screenplay"},
    )
    assert detail["content"]["text"] == paid_text
    assert not await send(
        client,
        "GET",
        f"{second_url}/versions",
        params={"deleted": True, "format": "screenplay"},
    )


async def test_selection_respects_layout_limits_and_isolation(
    app, client, configured, account_factory
):
    project = configured[1]
    one, _, _ = await with_prose(client, project, "At the gate.")
    excluded, _, _ = await with_prose(client, project, "Past the bridge.")
    no_prose = (await make_scene(client, project))["id"]
    fake = setup(app, configured, [])
    async with writer(app, configured) as (session, row):
        await OutputLayouts(session, row).save(
            "screenplay",
            ScreenplayLayoutSettings(),
            [LayoutMark(scene_id=UUID(excluded), left_out=True)],
            0,
        )
    preview = PREFIX.format(project_id=project) + "/screenplay-preview"
    shown = await send(client, "POST", preview, json={"scene_ids": [one, excluded]})
    assert shown["calls"] == 1 and shown["skipped_scene_ids"] == [excluded]
    await send(client, "POST", preview, status=409, json={"scene_ids": [no_prose]})
    for ids in ([one, one], [one] * 11, []):
        await send(client, "POST", preview, status=422, json={"scene_ids": ids})
    other_project = await create_project(client)
    await send(
        client,
        "POST",
        PREFIX.format(project_id=other_project) + "/screenplay-preview",
        status=404,
        json={"scene_ids": [one]},
    )
    outsider = await account_factory()
    await login(client, outsider.email)
    await send(client, "POST", preview, status=404, json={"scene_ids": [one]})
    assert not fake.requests


async def test_screenplay_submission_is_pinned_and_recovers_without_replaying(
    app, client, configured
):
    project = configured[1]
    scene, url, prose_id = await with_prose(client, project, "The bell rang.")
    fake = setup(
        app, configured, [Shot("场景：站台\n△ 风起。\n旅客（画外音）：等候。")]
    )
    endpoint = PREFIX.format(project_id=project)
    preview = await send(
        client, "POST", endpoint + "/screenplay-preview", json={"scene_ids": [scene]}
    )
    submission = {
        "previous_run_id": None,
        "context_digest": preview["context_digest"],
    }
    token = str(uuid4())
    payload = adaptation_body([scene], session_id=token, scene_submission=submission)
    changed = await send(
        client,
        "POST",
        endpoint,
        status=409,
        json={
            **payload,
            "scene_submission": {**submission, "context_digest": "0" * 64},
        },
    )
    assert changed["error"]["params"]["context_changed"] is True
    assert not fake.requests
    run = await send(client, "POST", endpoint, status=202, json=payload)
    result = await terminal(client, f"{endpoint}/{run['id']}")
    assert result["status"] == "succeeded"
    recovered = await send(client, "POST", endpoint, status=202, json=payload)
    assert recovered["id"] == run["id"]
    await send(
        client,
        "POST",
        endpoint,
        status=409,
        json={**payload, "session_id": str(uuid4())},
    )
    assert len(fake.requests) == 1
    version_id = result["scene_outcomes"][0]["version_id"]
    version = await send(
        client, "GET", f"{url}/versions/{version_id}", params={"format": "screenplay"}
    )
    assert [line["kind"] for line in version["screenplay_lines"]] == [
        "scene",
        "action",
        "speech",
    ]
    assert version["screenplay_lines"][-1]["aside"] == "画外音"
    assert version["source_version_id"] == prose_id
    assert (await send(client, "GET", f"{url}/versions/{prose_id}"))["content"][
        "text"
    ] == "The bell rang."


async def test_ten_scenes_are_dispatched_in_selection_order(app, client, configured):
    project = configured[1]
    scenes = [
        await with_prose(client, project, f"The lamp at gate {number}.")
        for number in range(10)
    ]
    ids = [scene[0] for scene in reversed(scenes)]
    fake = setup(
        app,
        configured,
        [Shot(f"The lamp burns at gate {number}.") for number in reversed(range(10))],
    )
    preview = await send(
        client,
        "POST",
        PREFIX.format(project_id=project) + "/screenplay-preview",
        json={"scene_ids": ids},
    )
    assert preview["calls"] == 10 and not fake.requests
    run = await adapt(client, project, ids)
    # Observe completion without running a cost query for every poll of this batch.
    task = app.state.runner._tasks.get(UUID(run.rsplit("/", 1)[1]))
    if task is not None:
        await wait_with_active_timeout(asyncio.shield(task), 30)
    completed = await send(client, "GET", run)
    assert (
        completed["status"] == "succeeded" and completed["anchor"]["scene_ids"] == ids
    )
    assert len(fake.requests) == 10
    for number, request in zip(reversed(range(10)), fake.requests, strict=True):
        assert any(
            f"The lamp at gate {number}." in part.content for part in request.messages
        )
