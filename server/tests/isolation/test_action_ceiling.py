import ast
import asyncio
import json
import random
from collections.abc import AsyncGenerator
from dataclasses import replace
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.ai.catalogue import Candidate, Catalogue
from app.ai.errors import ProviderUnavailable
from app.ai.estimate import FRAMING, Expected, PlannedCall, bound
from app.ai.metering import actions, calls, payer_errors, pending_calls
from app.ai.payer import ActionOutcome, CallRecord
from app.ai.providers.fake import FakeAdapter
from app.ai.router import AiRouter
from app.ai.types import (
    CallContext,
    Capability,
    Message,
    ProviderCredential,
    TextDelta,
    TextRequest,
    TextResult,
    Usage,
)
from app.core.config import SERVER_DIR
from app.core.errors import AppError
from app.db.models import ModelCall
from app.db.types import nusd_to_usd_str
from app.services.assist import runs as assist_runs
from app.services.assist.tools import TOOLS
from app.services.scene_context_data import SCENE_RUN_TOOLS
from tests.isolation.registry import AccountFactory
from tests.isolation.test_adoption import make_node
from tests.isolation.test_assist import PREFIX, project, terminal
from tests.isolation.test_payer import app as app
from tests.isolation.test_payer import sample as sample
from tests.isolation.test_scene_api import make_scene, path
from tests.isolation.test_scene_budget import set_budget
from tests.isolation.test_scene_generation import ScenesFake
from tests.isolation.test_screenplay_adapt import with_prose
from tests.payer_sample import PayerSample
from tests.test_identities import login

PRICES = {
    "token_in": "4.00",
    "token_cache_write": "5.00",
    "token_cache_read": "0.20",
    "token_out": "20.00",
}


def request_for(text: str = "雨落在窗沿。", cap: int = 30) -> TextRequest:
    return TextRequest(messages=[Message(role="user", content=text)], max_tokens=cap)


class MaxUsage(FakeAdapter):
    supports_json_schema = True

    def result(self, request: TextRequest, text: str) -> TextResult:
        plan = PlannedCall.of("strong", None, request)
        receipt = bound(
            plan,
            "anthropic",
            "sample",
            request.max_tokens,
            PRICES,
            bounded_output=True,
            supports_schema=True,
        )
        return TextResult(
            text=text,
            stop_reason="end",
            usage=Usage(
                token_in=0,
                token_cache_write=receipt.input_tokens,
                token_out=receipt.output_tokens,
            ),
        )

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        return self.result(request, self.text)

    async def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]:
        yield TextDelta(text=self.text)
        yield self.result(request, self.text)


@pytest.fixture
def locale() -> str:
    return "en"


@pytest.fixture
async def reserving(
    app: FastAPI,
    sample: PayerSample,
    client: AsyncClient,
    account_factory: AccountFactory,
    locale: str,
):
    user = await account_factory(locale=locale)
    await login(client, user.id)
    ai: AiRouter = app.state.ai
    ai.catalogue = Catalogue(
        tiers={"text.strong": (), "text.fast": ()},
        output_limits={"anthropic": {"sample": 128_000}},
    )
    ai.meter.prices = {"anthropic": {"sample": PRICES}}
    sample.payer.reserves = True
    return ai, sample.payer, user.id


def test_utf8_bound_covers_fake_tokenizer() -> None:
    randomizer = random.Random(103)
    for _ in range(150):
        strings = [
            "".join(
                randomizer.choices("雾雨é🦊あ\\\tAa", k=randomizer.randrange(1, 100))
            )
            for _ in range(randomizer.randrange(1, 10))
        ]
        request = TextRequest(
            system=strings[0],
            messages=[Message(role="user", content=s) for s in strings],
            stop=["终"],
            json_schema={"description": "雾"},
            max_tokens=32,
        )
        plan = PlannedCall.of("strong", None, request)
        for provider, (request_frame, message_frame) in FRAMING.items():
            receipt = bound(
                plan,
                provider,
                "sample",
                32,
                PRICES,
                bounded_output=True,
                supports_schema=True,
            )
            fake_tokens = sum(
                len(s.encode("utf-8"))
                for s in [strings[0], *strings, "终", '{"description":"雾"}']
            )
            assert (
                receipt.input_tokens
                >= fake_tokens + request_frame + (len(strings) + 1) * message_frame
            )


def test_expected_cost_can_be_available_without_a_ceiling() -> None:
    plan = PlannedCall.of("strong", None, request_for(), Expected(10, 20, 40, 50))
    pair = bound(
        plan,
        "anthropic",
        "sample",
        30,
        {"token_in": "4", "token_out": "20"},
        bounded_output=False,
        supports_schema=True,
    )
    assert pair.ceiling_nusd is None and pair.output_tokens is None
    assert pair.expected_nusd == (840_000, 1_080_000)


@pytest.mark.parametrize(
    "case", ["extra", "grown", "unknown", "overreported", "failed_usage", "unsent"]
)
async def test_dispatch_guard(reserving, case):
    ai, payer, owner = reserving
    planned = request_for()
    plan = PlannedCall.of("strong", None, planned)
    # Leave a second slot to exercise the monetary guard or over-reporting
    # marker independently of the planned call count.
    plans = (
        [plan, replace(plan, max_tokens=1)]
        if case in {"unknown", "overreported", "failed_usage"}
        else [plan]
    )
    ai.adapters = {"anthropic": MaxUsage()}
    async with ai.open_action(owner, "ceiling-test", payer.id, plans) as action:
        ctx = CallContext(owner, action.id)

        async def send(payload=planned, **kwargs):
            return await ai.generate_text(
                ctx, Capability.TEXT, "strong", payload, **kwargs
            )

        if case == "unsent":
            start = iter((True, True, False))
            with pytest.raises(asyncio.CancelledError):
                await send(can_start=lambda: next(start))
            assert (await send()).result.text
        elif case == "grown":
            with pytest.raises(AppError, match="ai.ceiling_reached"):
                await send(request_for("雨" * 80))
        elif case == "failed_usage":

            class FailedAtBound(MaxUsage):
                async def generate_text(self, request, credential):
                    credential.usage = self.result(request, "").usage
                    raise ProviderUnavailable()

            ai.adapters = {"anthropic": FailedAtBound()}
            with pytest.raises(AppError, match="ai.all_credentials_failed"):
                await send()
            with pytest.raises(AppError, match="ai.ceiling_reached"):
                await send()
        else:
            if case == "unknown":
                ai.adapters = {"anthropic": FakeAdapter()}
            if case == "overreported":
                ai.adapters = {
                    "anthropic": FakeAdapter(usage=Usage(token_in=1, token_out=31))
                }
            await send()
            with pytest.raises(AppError, match="ai.ceiling_reached"):
                await send(request_for(cap=1) if case == "overreported" else planned)
        async with ai.meter.read() as session:
            assert not await pending_calls(session, owner).list()
            rows = await calls(session, owner).list()
            assert len(rows) == (0 if case == "grown" else 2 if case == "unsent" else 1)
    if case == "overreported":
        report = payer.observed[0]
        assert (
            isinstance(report, CallRecord)
            and report.over_ceiling
            and report.usage["token_out"] == 31
        )
    if case == "unsent":
        report, _, close = payer.observed
        assert isinstance(report, CallRecord) and not report.may_have_been_billed
        assert isinstance(close, ActionOutcome) and close.unknown_cost_calls == 0


async def test_concurrent_dispatch_and_reconciliation(reserving, account_factory):
    ai, payer, owner = reserving
    entered = asyncio.Event()
    release = asyncio.Event()

    class Held(MaxUsage):
        async def generate_text(self, request, credential):
            entered.set()
            await release.wait()
            return await super().generate_text(request, credential)

    ai.adapters = {"anthropic": Held()}
    payer.fail.add("settled")
    planned = request_for()
    first_call = PlannedCall.of("strong", None, planned)
    async with ai.open_action(
        owner, "ceiling-test", payer.id, [first_call, replace(first_call, max_tokens=1)]
    ) as action:
        ctx = CallContext(owner, action.id)
        async with asyncio.TaskGroup() as group:
            first = group.create_task(
                ai.generate_text(ctx, Capability.TEXT, "strong", planned)
            )
            await asyncio.wait_for(entered.wait(), 10)
            try:
                with pytest.raises(AppError, match="ai.ceiling_reached"):
                    await ai.generate_text(ctx, Capability.TEXT, "strong", planned)
            finally:
                release.set()
        assert first.result().cost_nusd < action.ceiling_nusd
    other = await account_factory()
    async with ai.meter.read() as session:
        [repair] = await payer_errors(session, owner, payer)
        assert repair.action_id == action.id and repair.outcome.status == "succeeded"
        assert repair.calls == (payer.observed[0],)
        assert not await payer_errors(session, other.id, payer)


async def test_skips_unpriced_and_unbounded_pairs(reserving):
    ai, payer, owner = reserving
    ai.catalogue = Catalogue(
        tiers={
            "text.strong": (
                Candidate(provider="anthropic", model="unbounded"),
                Candidate(provider="anthropic", model="unpriced"),
                Candidate(provider="anthropic", model="bounded"),
            )
        },
        unbounded_output={"anthropic": frozenset({"unbounded"})},
    )
    ai.meter.prices = {"anthropic": {"unbounded": PRICES, "bounded": PRICES}}
    ai.adapters = {"anthropic": MaxUsage()}
    request = request_for()
    plan = [PlannedCall.of("strong", None, request)]
    async with ai.meter.read() as session:
        estimate = await ai.estimate(session, owner, payer.id, plan)
    assert [pair.model for pair in estimate.calls[0].candidates] == ["bounded"]
    async with ai.open_action(owner, "ceiling-test", payer.id, plan) as action:
        await ai.generate_text(
            CallContext(owner, action.id), Capability.TEXT, "strong", request
        )
    [report, _] = payer.observed
    assert isinstance(report, CallRecord) and report.model == "bounded"


@pytest.mark.parametrize("stream", [False, True])
async def test_dispatch_sends_the_payload_it_sized(reserving, monkeypatch, stream):
    ai, payer, owner = reserving
    request = request_for()
    credential = payer.credential
    expected = PlannedCall.of("strong", None, request)

    async def mutate(*args):
        request.messages.append(Message(role="user", content="雨" * 1000))
        return await credential(*args)

    monkeypatch.setattr(payer, "credential", mutate)
    ai.adapters = {"anthropic": MaxUsage()}
    async with ai.open_action(owner, "ceiling-test", payer.id, [expected]) as action:
        ctx = CallContext(owner, action.id)
        if stream:
            async for _ in ai.stream_text(ctx, Capability.TEXT, "strong", request):
                pass
        else:
            await ai.generate_text(ctx, Capability.TEXT, "strong", request)
    [report, _] = payer.observed
    assert isinstance(report, CallRecord) and report.cost_nusd == action.ceiling_nusd
    assert not report.over_ceiling


async def test_deleted_project_cannot_dispatch(reserving, client):
    ai, payer, owner = reserving
    project_id = await project(client)
    request = request_for()
    ai.adapters = {"anthropic": MaxUsage()}
    async with ai.open_action(
        owner,
        "ceiling-test",
        payer.id,
        [PlannedCall.of("strong", None, request)],
        project_id=project_id,
    ) as action:
        assert (await client.delete(f"/api/projects/{project_id}")).status_code == 204
        with pytest.raises(AppError, match="not_found"):
            await ai.generate_text(
                CallContext(owner, action.id, project_id),
                Capability.TEXT,
                "strong",
                request,
            )
        async with ai.meter.read() as session:
            assert not await calls(session, owner).list()
            assert not await pending_calls(session, owner).list()


@pytest.mark.parametrize(
    ("locale", "charge_text"), [("en", "not charged"), ("zh-CN", "未收费")]
)
async def test_outline_context_growth_has_translated_refusal(
    reserving, client, monkeypatch, charge_text
):
    ai, payer, owner = reserving
    ai.adapters = {"anthropic": MaxUsage()}
    project_id = await project(client)
    assemble = assist_runs.outline_request

    async def grown(*args):
        request, manifest = await assemble(*args)
        return request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    Message(role="user", content="新雨" * 9000),
                ]
            }
        ), manifest

    # The route holds the original function to size the request before handing
    # the run to the worker, which reads the now-grown context.
    monkeypatch.setattr(assist_runs, "outline_request", grown)
    url = PREFIX.format(project_id=project_id)
    started = await client.post(
        url,
        json={
            "tool": "free_question",
            "payer": payer.id,
            "input": {"question": "怎样描写雨声？"},
        },
    )
    assert started.status_code == 202, started.text
    result = await terminal(client, f"{url}/{started.json()['id']}")
    assert result["error_code"] == "ai.ceiling_reached"
    assert charge_text in result["error_message"]
    async with ai.meter.read() as session:
        assert not await calls(session, owner).list()
        assert not await pending_calls(session, owner).list()


async def test_scene_quote_budget_amount_and_totals(reserving, client):
    ai, payer, owner = reserving
    sample_project = await project(client)
    await set_budget(client, sample_project, "0")
    key = await client.post(
        "/api/me/credentials",
        json={
            "provider": "anthropic",
            "label": "Sample",
            "key": "invented-own-key",
            "tier_models": {"text.strong": "sample"},
        },
    )
    assert key.status_code == 201, key.text
    scene = await make_scene(client, sample_project)
    ai.adapters = {"anthropic": MaxUsage()}
    data = {"tool": "scene_write", "direction": "描写雨落在空椅上。"}
    scene_url = f"{path(sample_project)}/{scene['id']}"
    own_preview_before = await client.post(f"{scene_url}/context-preview", json=data)
    assert own_preview_before.status_code == 200
    estimate = await client.post(
        f"{scene_url}/context-preview", json={**data, "payer": payer.id}
    )
    assert estimate.status_code == 200, estimate.text
    assert "quote" in estimate.json() and "budget_usd" not in estimate.json()
    url = PREFIX.format(project_id=sample_project)
    body = {
        "tool": "scene_write",
        "anchor": {"scene_id": scene["id"]},
        "input": {"direction": data["direction"]},
    }
    run = await client.post(url, json={**body, "payer": payer.id})
    assert run.status_code == 202, run.text
    assert run.json()["quote"] == estimate.json()["quote"]
    result = await terminal(client, f"{url}/{run.json()['id']}")
    assert result["status"] == "succeeded", result
    action_id = result["action_id"]
    detail = (await client.get(f"/api/me/usage/actions/{action_id}")).json()
    assert "cost_usd" not in detail and detail["calls"][0]["usage"]
    assert detail["amount"] == {"unit": payer.unit, "value": "1"}
    assert all("cost_usd" not in line for line in detail["calls"][0]["usage"])
    async with ai.meter.read() as session:
        action = await actions(session, owner).get(UUID(action_id))
        summary = (
            await client.get(f"/api/me/usage/summary?month={action.created_at:%Y-%m}")
        ).json()
    assert summary["known_cost_usd"] == "0" and summary["models"] == []
    own_preview_after = await client.post(f"{scene_url}/context-preview", json=data)
    assert own_preview_after.content == own_preview_before.content
    measured = await client.post(
        f"{scene_url}/context-preview", json={**data, "payer": payer.id}
    )
    assert measured.status_code == 200, measured.text
    assert measured.json()["quote"]["low"] is not None
    regular = await client.post(url, json=body)
    assert regular.status_code == 409 and "budget" in regular.json()["error"]["code"]


OUTLINE_INPUT = {
    "arrange": {},
    "import_outline": {"text": "渡口下雨，一把伞留在木门旁边。"},
    "free_question": {"question": "这里的雨声可以怎样写？"},
    "bridge": {},
    "justify": {"need": "守候雨停"},
    "ground_emotion": {},
    "enrich_cast": {},
    "stress_test": {},
    "flesh_out": {},
}
SCENE_TOOLS = {
    "scene_approaches",
    "scene_write",
    "scene_revise",
    "scene_continue",
    "screenplay_adapt",
}


def test_operation_inventory() -> None:
    assert set(OUTLINE_INPUT) == set(TOOLS)
    assert SCENE_TOOLS == set(SCENE_RUN_TOOLS)
    sites = {}
    root = SERVER_DIR / "app"
    for source in root.rglob("*.py"):
        relative = source.relative_to(root)
        if relative.parts[0] == "ai":
            continue
        invocations = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"generate_text", "stream_text"}
        ]
        if invocations:
            sites[relative.as_posix()] = len(invocations)
    assert sites == {
        "api/playground.py": 2,
        "services/assist/runs.py": 1,
        "services/scene_generation.py": 2,
        "services/review/runs.py": 1,
    }


@pytest.mark.parametrize("tool", [*OUTLINE_INPUT, *sorted(SCENE_TOOLS), "review"])
@pytest.mark.parametrize("size", ["standard", "wide"])
async def test_operation_ceiling_at_maximum_usage(reserving, client, tool, size):
    ai, payer, owner = reserving
    project_id = await project(client)
    url = PREFIX.format(project_id=project_id)
    body = {"tool": tool, "payer": payer.id}
    expected_calls = 1
    text = "一盏灯照着窗沿，等雨的人听见水珠落地。" * 60
    if tool in OUTLINE_INPUT:
        node = await make_node(
            client,
            project_id,
            "窗边的灯",
            purpose="描写等雨的人",
            body=text,
            unplaced=tool == "arrange",
        )
        if tool == "bridge":
            body["anchor"] = {"after_id": node}
        elif tool in {"justify", "ground_emotion", "flesh_out"}:
            body["anchor"] = {"node_id": node}
        body["input"] = OUTLINE_INPUT[tool]
        ai.adapters = {
            "anthropic": MaxUsage(
                '{"items":[{"kind":"answer","content":{"text":"留一点雨声。"}}]}'
            )
        }
    elif tool == "review":
        scene_id, _, version_id = await with_prose(client, project_id, text)
        url = f"/api/projects/{project_id}/scenes/{scene_id}/reviews"
        body = {"version_id": version_id, "payer": payer.id}
        ai.adapters = {"anthropic": MaxUsage('{"findings":[]}')}
        preview = await client.post(f"{url}/preview", json=body)
        assert preview.status_code == 200, preview.text
        assert "quote" in preview.json() and "ceiling_usd" not in preview.json()
    elif tool == "screenplay_adapt":
        first, _, _ = await with_prose(client, project_id, text)
        second, _, _ = await with_prose(client, project_id, text[:800])
        selected = [first, second]
        body["anchor"] = {"scene_ids": selected}
        ai.adapters = {"anthropic": MaxUsage("场景：窗边　夜\n▲ 雨落在窗沿。")}
        preview = await client.post(
            f"{url}/screenplay-preview", json={"scene_ids": selected, "payer": payer.id}
        )
        assert preview.status_code == 200, preview.text
        assert "quote" in preview.json() and "estimate" not in preview.json()
        expected_calls = 2
    else:
        await with_prose(client, project_id, "\n\n".join([text] * 16))
        scene_id, _, base = await with_prose(client, project_id, text)
        body["anchor"] = {"scene_id": scene_id}
        inputs = {"context_size": size}
        options = MaxUsage(json.dumps({"items": ScenesFake.options()}))
        if tool == "scene_write":
            ai.adapters = {"anthropic": options}
            options_run = await client.post(
                url,
                json={
                    "tool": "scene_approaches",
                    "payer": payer.id,
                    "anchor": {"scene_id": scene_id},
                    "input": {"context_size": size},
                },
            )
            assert options_run.status_code == 202, options_run.text
            options_result = await terminal(client, f"{url}/{options_run.json()['id']}")
            inputs["approach_item_ids"] = [
                item["id"] for item in options_result["items"][:2]
            ]
            assert len(inputs["approach_item_ids"]) == 2
            expected_calls = 2
        elif tool in {"scene_revise", "scene_continue"}:
            inputs["base_version_id"] = base
            if tool == "scene_revise":
                inputs["instruction"] = "加一处雨滴的细节。"
        body["input"] = inputs
        ai.adapters = {
            "anthropic": options
            if tool == "scene_approaches"
            else MaxUsage("雨仍轻轻落下。")
        }
    response = await client.post(url, json=body)
    assert response.status_code == 202, response.text
    data = response.json()
    if tool == "review":
        item = f"/api/projects/{project_id}/reviews/{data['id']}"
        ceiling = preview.json()["quote"]["ceiling"]
    else:
        item = f"{url}/{data['id']}"
        ceiling = data["quote"]["ceiling"]
    assert ceiling is not None
    result = await terminal(client, item)
    assert result["error_code"] != "ai.ceiling_reached", result
    async with ai.meter.read() as session:
        action = await actions(session, owner).get(UUID(result["action_id"]))
        records = await calls(session, owner).list(
            extra=(ModelCall.action_id == action.id,)
        )
    assert action.planned_input_sizes is not None
    assert len(records) == expected_calls == len(action.planned_input_sizes)
    assert sum(record.ceiling_nusd for record in records) == action.ceiling_nusd
    if tool == "review":
        assert ceiling == nusd_to_usd_str(action.ceiling_nusd)
        assert result["amount"] == {"unit": payer.unit, "value": "1"}
    reports = [
        record
        for record in payer.observed
        if isinstance(record, CallRecord) and record.id in {row.id for row in records}
    ]
    assert len(reports) == expected_calls and all(
        report.cost_nusd == report.ceiling_nusd and not report.over_ceiling
        for report in reports
    )


async def test_review_refuses_request_larger_than_its_plan(
    reserving, client, monkeypatch
):
    ai, payer, owner = reserving
    project_id = await project(client)
    scene_id, _, version_id = await with_prose(client, project_id, "A lamp is lit.")
    adapter = MaxUsage('{"findings":[]}')
    ai.adapters = {"anthropic": adapter}
    generate = ai.generate_text

    async def oversize(context, capability, tier, request, **kwargs):
        changed = request.model_copy(
            update={
                "messages": [*request.messages, Message(role="user", content="Extra")],
            }
        )
        return await generate(context, capability, tier, changed, **kwargs)

    monkeypatch.setattr(ai, "generate_text", oversize)
    url = f"/api/projects/{project_id}/scenes/{scene_id}/reviews"
    response = await client.post(
        url, json={"version_id": version_id, "payer": payer.id}
    )
    assert response.status_code == 202, response.text
    result = await terminal(
        client, f"/api/projects/{project_id}/reviews/{response.json()['id']}"
    )
    assert result["status"] == "failed" and result["error_code"] == "ai.ceiling_reached"
    async with ai.meter.read() as session:
        assert not await calls(session, owner).list(
            extra=(ModelCall.action_id == UUID(result["action_id"]),),
        )
