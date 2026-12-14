import asyncio
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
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
from tests.isolation.test_scene_generation import (
    Shot,
    enqueue_scene,
    get_options,
    see_progress,
    setup,
)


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
    assert not first["budget_unreliable"] and not first["price_unavailable"]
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
    assert no_price["budget_unreliable"] and no_price["price_unavailable"]
    assert no_price["pricing_status"] == "missing_price"
    await set_budget(client, project, "0")
    enqueued = PREFIX.format(project_id=project)
    body = {"tool": "scene_approaches", "anchor": {"scene_id": scene_id}}
    price_error = await send(client, "POST", enqueued, status=409, json=body)
    assert "model price is unavailable" in price_error["error"]["message"]
    [credential] = await send(client, "GET", "/api/me/credentials")
    await send(client, "DELETE", f"/api/me/credentials/{credential['id']}", status=204)
    no_key = await preview(client, project, scene_id)
    assert all(size["estimate"] is None for size in no_key["sizes"])
    assert no_key["budget_unreliable"] and not no_key["price_unavailable"]
    assert no_key["pricing_status"] == "no_usable_key"
    key_error = await send(client, "POST", enqueued, status=409, json=body)
    assert key_error["error"]["params"]["pricing_status"] == "no_usable_key"
    assert "No usable key" in key_error["error"]["message"]
    assert "model price" not in key_error["error"]["message"]
    assert len(fake.planner_requests) == 1


def test_writer_estimate_prices_whole_runs_and_respects_output_cap():
    context = ContextSizePreview(
        context_digest="0" * 64,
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
    assert estimate.low_usd == "0.0000006"
    assert estimate.high_usd == "0.0000012"


def test_writer_range_includes_every_cache_read_or_write_and_measured_overrun():
    context = ContextSizePreview(
        context_digest="0" * 64,
        context_size="standard",
        available=True,
        common_characters=9970,
        limit=12000,
        common_blocks=[],
        per_call_characters=[470, 470, 480],
        cut_details=[],
        pov_shortened=False,
    )
    prices = {
        "token_in": "5",
        "token_out": "25",
        "token_cache_write": "6.25",
        "token_cache_read": "0.5",
    }
    sample = RateSample("scene_write", Fraction(1), Fraction(1), 2500, 2500)
    rates = EstimateRates("scene_calls", (sample,), prices, True)
    estimate = estimate_cost(context, rates, "scene_write", 2500, 8192)
    assert estimate is not None
    assert estimate.measured_calls == 1
    assert estimate.low_usd == "0.209555"
    assert estimate.high_usd == "0.3815375"
    assert Decimal(estimate.low_usd).quantize(
        Decimal("0.001"), ROUND_HALF_UP
    ) == Decimal("0.210")
    assert Decimal(estimate.high_usd).quantize(
        Decimal("0.001"), ROUND_HALF_UP
    ) == Decimal("0.382")
    cold = estimate_cost(
        context,
        EstimateRates("scene_calls", (sample,), prices, False),
        "scene_write",
        2500,
        8192,
    )
    assert cold is not None
    assert Decimal(cold.high_usd).quantize(Decimal("0.001"), ROUND_HALF_UP) == Decimal(
        "0.344"
    )
    first_write = Decimal(estimate.low_usd) + (
        Decimal(context.common_characters)
        * (Decimal("6.25") - Decimal("0.5"))
        / 1_000_000
    )
    assert first_write.quantize(Decimal("0.001"), ROUND_HALF_UP) == Decimal("0.267")

    overrun = RateSample("scene_write", Fraction(1), Fraction(1), 3000, 2500)
    rates = EstimateRates("scene_calls", (sample, overrun), prices, True)
    wider = estimate_cost(context, rates, "scene_write", 2500, 8192)
    assert wider is not None and wider.measured_calls == 2
    assert Decimal(wider.high_usd) - Decimal(estimate.high_usd) == Decimal("0.0375")


def test_estimate_low_end_uses_the_smallest_uncut_share_of_the_target():
    context = ContextSizePreview(
        context_digest="0" * 64,
        context_size="standard",
        available=True,
        common_characters=15000,
        limit=45000,
        common_blocks=[],
        per_call_characters=[0],
        cut_details=[],
        pov_shortened=False,
    )
    unit_rate = Fraction(1)
    samples = (
        RateSample("scene_write", unit_rate, unit_rate, 3800, 5000),
        RateSample("scene_write", unit_rate, unit_rate, 10, 1000, cut_short=True),
    ) + tuple(
        RateSample("scene_write", unit_rate, unit_rate, size, 2500)
        for size in (1800, 1900, 2000, 2100, 2500)
    )
    rates = EstimateRates(
        "scene_calls",
        samples,
        {
            "token_in": "5",
            "token_out": "25",
            "token_cache_write": "6.25",
            "token_cache_read": "0.5",
        },
        True,
    )
    estimate = estimate_cost(context, rates, "scene_write", 2500, 8192)
    assert estimate is not None and estimate.measured_calls == 7
    assert estimate.low_usd == "0.0525"
    assert Decimal(estimate.low_usd) + Decimal("0.0175") == Decimal("0.07")


async def test_budget_confirmation_is_fresh_explicit_and_single_use(
    app, client, configured, monkeypatch
):
    _, project, _, _ = configured
    scene = await make_scene(client, project)
    await set_budget(client, project, "0")
    await send(
        client,
        "PUT",
        "/api/local/settings/locale",
        status=204,
        json={"locale": "zh-CN"},
    )
    fake = setup(app, configured, [Shot("A bell rang.")])
    url = PREFIX.format(project_id=project)
    original = run_body(scene["id"])
    rejected = await send(client, "POST", url, status=409, json=original)
    params = rejected["error"]["params"]
    assert rejected["error"]["code"] == "scenes.budget_reached"
    assert params["budget_usd"] == params["known_cost_usd"] == "0"
    assert params["new_budget_usd"] is None
    assert "每次运行前都会询问" in rejected["error"]["message"]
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
        *(client.post(url, json=approved) for _ in range(3))
    )
    assert sorted(reply.status_code for reply in submissions) == [202, 409, 409]
    run = next(reply.json() for reply in submissions if reply.status_code == 202)
    for reply in submissions:
        if reply.status_code == 409:
            assert reply.json()["error"]["code"] == "scenes.budget_confirmation_used"
            assert reply.json()["error"]["params"]["run_id"] == run["id"]
    await terminal(client, f"{url}/{run['id']}")
    again = await send(client, "POST", url, status=409, json=approved)
    assert again["error"]["params"]["run_id"] == run["id"]
    assert "confirmation_receipt" not in str(
        await send(client, "GET", f"{url}/{run['id']}")
    )
    assert len(fake.requests) == 1


async def test_budget_counts_an_inflight_call_and_erased_runs(app, client, configured):
    _, project, _, ai = configured
    ai.meter.prices["anthropic"]["sample"].update(
        token_cache_write="0.001", token_cache_read="0.001"
    )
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
            "unknown_cost_calls": 0,
            "unsettled_calls": 1,
            "active_runs": 1,
            "budget_unreliable": False,
        }
        assert {key: params[key] for key in asserted} == asserted
        assert "Calls with unknown cost" not in rejected["error"]["message"]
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
    assert after["error"]["params"]["new_budget_usd"] == "0.00000006"
    assert "increases to 0.00000006 USD" in after["error"]["message"]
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
    await set_budget(client, project, "10")
    raised = await preview(client, project, scene_id)
    assert raised["budget_usd"] == "10"


async def test_revise_preview_prices_the_whole_base_and_continue_only_the_rest(
    app, client, configured
):
    _, project, _, ai = configured
    ai.catalogue = ai.catalogue.model_copy(
        update={"output_limits": {"anthropic": {"sample": 16_000}}}
    )
    ai.meter.prices["anthropic"]["sample"].update(
        token_cache_write="0.001", token_cache_read="0.0001"
    )
    fake = setup(app, configured, [Shot("The gate opened.")])
    scene_id = (await make_scene(client, project))["id"]
    completed = await enqueue_scene(client, project, scene_id, {"direction": "Begin."})
    await terminal(client, completed)
    scene_url = f"{path(project)}/{scene_id}"
    await send(
        client,
        "PUT",
        f"{scene_url}/draft",
        json={"revision": 0, "text": "窗" * 29_000},
    )
    args = {"draft_revision": 1, "instruction": "Open the window."}
    summaries = [
        await send(
            client,
            "POST",
            f"{scene_url}/context-preview",
            json={"tool": tool, **args},
        )
        for tool in ("scene_revise", "scene_continue")
    ]
    revised, continued = summaries
    for revise, continuation in zip(revised["sizes"], continued["sizes"], strict=True):
        assert Decimal(revise["estimate"]["low_usd"]) > Decimal(
            continuation["estimate"]["high_usd"]
        )
    assert len(fake.requests) == 1
