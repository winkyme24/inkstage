import asyncio
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

from app.ai.errors import OutcomeUnknown
from app.db.base import utc_now
from app.services import scene_budget
from app.services.scene_context_data import ContextSizePreview
from app.services.scene_estimate import EstimateRates, RateSample, estimate_cost
from tests.isolation.test_assist import PREFIX, enqueue, terminal
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_assist import project as create_project
from tests.isolation.test_scene_api import make_scene, path, send
from tests.isolation.test_scene_generation import Shot, get_options, see_progress, setup


async def preview(client, project, scene_id):
    return await send(
        client,
        "POST",
        f"{path(project)}/{scene_id}/context-preview",
        json={"tool": "scene_approaches"},
    )


async def set_budget(client, project, amount):
    url = f"/api/projects/{project}/writing"
    data = await send(client, "GET", url)
    await send(client, "PUT", url, json={**data, "scene_budget_usd": amount})


def run_body(scene_id, *, direction="Start by the gate", confirmation=None):
    body = {
        "tool": "scene_write",
        "anchor": {"scene_id": scene_id},
        "input": {"direction": direction},
    }
    if confirmation is not None:
        body["budget_confirmation"] = confirmation
    return body


async def test_preview_uses_measured_project_rates_without_dispatch(
    app, client, configured
):
    _, project, outline_fake, ai = configured
    scene = await make_scene(client, project)
    scene_id = scene["id"]
    first = await preview(client, project, scene_id)
    assert first["calls"] == 1
    assert all(size["estimate"] is None for size in first["sizes"])
    assert outline_fake.request is None

    run = await enqueue(client, project)
    await terminal(client, f"{PREFIX.format(project_id=project)}/{run['id']}")
    outline_fake.request = None
    fallback = await preview(client, project, scene_id)
    for size in fallback["sizes"]:
        estimate = size["estimate"]
        assert estimate["source"] == "outline_runs"
        assert estimate["measured_calls"] == 1
        assert 0 < Decimal(estimate["low_usd"]) <= Decimal(estimate["high_usd"])
    assert outline_fake.request is None

    fake = setup(app, configured, [])
    await get_options(client, project, scene_id)
    observed = await preview(client, project, scene_id)
    assert observed["known_cost_usd"] == "0.000000012"
    for size in observed["sizes"]:
        assert size["estimate"]["source"] == "scene_calls"
        assert size["estimate"]["measured_calls"] == 1
    other_project = await create_project(client)
    other_scene = await make_scene(client, other_project)
    isolated = await preview(client, other_project, other_scene["id"])
    assert all(size["estimate"] is None for size in isolated["sizes"])
    del ai.meter.prices["anthropic"]["sample"]["token_out"]
    no_price = await preview(client, project, scene_id)
    assert all(size["estimate"] is None for size in no_price["sizes"])
    assert no_price["known_cost_usd"] == observed["known_cost_usd"]
    assert len(fake.planner_requests) == 1


def test_writer_estimate_prices_whole_runs_and_respects_output_cap():
    context = ContextSizePreview(
        context_size="standard",
        available=True,
        common_characters=100,
        limit=300,
        common_blocks=[],
        per_call_characters=[10, 20, 30],
        cut_details=[],
        pov_shortened=False,
    )
    rates = EstimateRates(
        source="scene_calls",
        samples=(RateSample("scene_write", Fraction(1), Fraction(1), 30),),
        prices={
            "token_in": "0.002",
            "token_out": "0.002",
            "token_cache_write": "0.003",
            "token_cache_read": "0.001",
        },
        cache_prefix=True,
    )
    estimate = estimate_cost(context, rates, "scene_write", 40, 30)
    assert estimate is not None
    assert estimate.low_usd == "0.0000008"
    assert estimate.high_usd == "0.0000009"


async def test_budget_confirmation_is_fresh_explicit_and_single_use(
    app, client, configured, monkeypatch
):
    _, project, _, _ = configured
    scene = await make_scene(client, project)
    await set_budget(client, project, "0")
    fake = setup(app, configured, [Shot("A bell rang.")])
    url = PREFIX.format(project_id=project)
    original = run_body(scene["id"])
    rejected = await send(client, "POST", url, status=409, json=original)
    params = rejected["error"]["params"]
    assert rejected["error"]["code"] == "scenes.budget_reached"
    assert params["budget_usd"] == params["known_cost_usd"] == "0"
    assert params["unknown_cost_calls"] == params["active_runs"] == 0
    token = params["confirmation"]
    await send(
        client,
        "POST",
        url,
        status=409,
        json=run_body(scene["id"], direction="Another direction", confirmation=token),
    )
    assert not fake.requests

    now = utc_now()
    monkeypatch.setattr(
        scene_budget,
        "utc_now",
        lambda: now + timedelta(seconds=scene_budget.CONFIRMATION_SECONDS + 1),
    )
    refreshed = await send(
        client, "POST", url, status=409, json={**original, "budget_confirmation": token}
    )
    assert not fake.requests
    approved = {
        **original,
        "budget_confirmation": refreshed["error"]["params"]["confirmation"],
    }
    submissions = await asyncio.gather(
        *(client.post(url, json=approved) for _ in range(2))
    )
    assert sorted(reply.status_code for reply in submissions) == [202, 409]
    run = next(reply.json() for reply in submissions if reply.status_code == 202)
    await terminal(client, f"{url}/{run['id']}")
    assert len(fake.requests) == 1


async def test_budget_counts_an_inflight_call_and_erased_runs(app, client, configured):
    _, project, _, _ = configured
    scene = await make_scene(client, project)
    scene_id = scene["id"]
    await set_budget(client, project, "0.000000024")
    released = asyncio.Event()
    fake = setup(
        app,
        configured,
        [
            Shot("A bell rang."),
            Shot("The gate opened.", pause=released),
            Shot("A cart passed through."),
            Shot("The bell", failure=OutcomeUnknown()),
        ],
    )
    options = await get_options(client, project, scene_id)
    url = PREFIX.format(project_id=project)
    start = await send(
        client,
        "POST",
        url,
        status=202,
        json={
            "tool": "scene_write",
            "anchor": {"scene_id": scene_id},
            "input": {"approach_item_ids": options[:2]},
        },
    )
    run_url = f"{url}/{start['id']}"
    try:
        await see_progress(client, run_url, 2)
        rejected = await send(client, "POST", url, status=409, json=run_body(scene_id))
        params = rejected["error"]["params"]
        asserted = {
            "known_cost_usd": "0.000000024",
            "unknown_cost_calls": 1,
            "active_runs": 1,
            "budget_unreliable": True,
        }
        assert {key: params[key] for key in asserted} == asserted
        shown = await preview(client, project, scene_id)
        assert {key: shown[key] for key in asserted} == asserted
    finally:
        released.set()
    assert (await terminal(client, run_url))["status"] == "succeeded"
    await send(client, "DELETE", run_url, status=204)
    after = await send(client, "POST", url, status=409, json=run_body(scene_id))
    assert after["error"]["params"]["known_cost_usd"] == "0.000000036"
    assert after["error"]["params"]["unknown_cost_calls"] == 0
    assert len(fake.requests) == 2
    assert after["error"]["params"]["budget_usd"] == "0.000000024"
    admitted = await send(
        client,
        "POST",
        url,
        status=202,
        json=run_body(scene_id, confirmation=after["error"]["params"]["confirmation"]),
    )
    assert (await preview(client, project, scene_id))["budget_usd"] == "0.00000006"
    assert (await terminal(client, f"{url}/{admitted['id']}"))["status"] == "succeeded"
    interrupted = await send(client, "POST", url, status=202, json=run_body(scene_id))
    last = await terminal(client, f"{url}/{interrupted['id']}")
    assert last["cost_usd"] is None
    shown = await preview(client, project, scene_id)
    assert shown["known_cost_usd"] == "0.000000048"
    assert shown["unknown_cost_calls"] == 1
    assert shown["budget_unreliable"] is True
