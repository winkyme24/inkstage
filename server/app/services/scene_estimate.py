from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor
from typing import Any, cast
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import Select, case, select
from sqlalchemy.sql.selectable import Subquery

from app.ai.catalogue import Provider, line_cost
from app.ai.estimate import Expected, PlannedCall
from app.ai.metering import calls, usage
from app.ai.payer import OWN_KEYS, Payer
from app.ai.router import AiRouter, Pair
from app.ai.types import TextRequest, Tier, Unit
from app.core.errors import AppError
from app.core.ownership import read_from_visible
from app.db.models import AssistRun, ModelCall, UsageEvent
from app.db.types import nusd_to_usd_str
from app.services.assist.measurements import CallMeasurement
from app.services.assist.runs import project_runs
from app.services.scene_context_data import (
    SCENE_RUN_TOOLS,
    ContextSizePreview,
    EstimateSource,
    SceneCostEstimate,
    ScenePricingStatus,
    SceneRunTool,
    scene_profile,
)
from app.services.scene_data import VersionFormat
from app.services.scenes import SceneStore


@dataclass(frozen=True)
class RateSample:
    tool: str
    input_rate: Fraction
    output_rate: Fraction
    output_characters: int
    target_output_characters: int | None = None
    cut_short: bool = False


@dataclass(frozen=True)
class EstimateRates:
    source: EstimateSource
    samples: tuple[RateSample, ...]
    prices: dict[Unit, str]
    cache_prefix: bool


@dataclass(frozen=True)
class EstimatePricing:
    pair: Pair
    prices: dict[Unit, str]
    cache_prefix: bool


async def scene_pricing(
    ai: AiRouter,
    store: SceneStore,
    tool: SceneRunTool,
    *,
    format: VersionFormat = "prose",
) -> tuple[EstimatePricing | None, ScenePricingStatus]:
    tier, role = scene_profile(tool, format)
    project = store.project
    pair = await ai.estimate_pair(store.session, project.owner_id, tier, role)
    if pair is None:
        return None, "no_usable_key"
    pricing = pair_pricing(ai, tool, pair, format=format)
    if not price_available(pricing):
        return None, "missing_price"
    return pricing, "priced"


def pair_pricing(
    ai: AiRouter, tool: SceneRunTool, pair: Pair, *, format: VersionFormat = "prose"
) -> EstimatePricing:
    prices = ai.meter.prices.get(cast(Provider, pair.provider), {}).get(pair.model, {})
    uncached = format == "screenplay" or tool in {
        "scene_approaches",
        "screenplay_adapt",
    }
    cached = pair.supports_cache_marks and not uncached
    return EstimatePricing(pair, prices, cached)


def price_available(pricing: EstimatePricing) -> bool:
    required: set[Unit] = {"token_in", "token_out"}
    if pricing.cache_prefix:
        required.update(("token_cache_write", "token_cache_read"))
    return required.issubset(pricing.prices)


async def revise_quote(
    ai: AiRouter,
    store: SceneStore,
    length: int,
    *,
    format: VersionFormat = "prose",
    payer: Payer | None = None,
) -> tuple[int, EstimateRates | None, ScenePricingStatus]:
    (quote,) = await output_quotes(
        ai, store, "scene_revise", [length], format=format, payer=payer
    )
    if length > quote.limit:
        raise AppError(
            "scenes.revise_no_room", 409, {"limit": quote.limit, "length": length}
        )
    return quote.tokens, quote.rates, quote.pricing_status


@dataclass(frozen=True)
class OutputQuote:
    tokens: int
    limit: int
    rates: EstimateRates | None = None
    pricing_status: ScenePricingStatus = "no_usable_key"


async def output_quotes(
    ai: AiRouter,
    store: SceneStore,
    tool: SceneRunTool,
    lengths: list[int],
    *,
    format: VersionFormat = "prose",
    tier_override: Tier | None = None,
    payer: Payer | None = None,
) -> list[OutputQuote]:
    if not lengths:
        return []
    tier, role = scene_profile(tool, format)
    owner = store.project.owner_id
    if payer is None or payer.id == OWN_KEYS:
        pairs = [
            pair
            async for pair in ai.usable_pairs(
                store.session, owner, tier_override or tier, role
            )
        ]
    else:
        pairs, _ = await ai.candidates(
            store.session, owner, payer, tier_override or tier, role
        )
        if payer.reserves:
            pairs = [pair for pair in pairs if ai.supports_ceiling(pair)]
            if not pairs:
                raise AppError("ai.no_bounded_model", 422)
    measured: dict[tuple[str, str], EstimateRates | None] = {}

    async def samples(pair: Pair) -> EstimateRates | None:
        key = (pair.provider, pair.model)
        if key not in measured:
            measured[key] = await rates_for_scene(
                store,
                pair_pricing(ai, tool, pair, format=format),
                own_keys=payer is None or payer.id == OWN_KEYS,
            )
        return measured[key]

    rates = await samples(pairs[0]) if pairs else None
    rate = max(row.output_rate for row in rates.samples) if rates else Fraction(3, 2)
    buffered_rate = rate * Fraction(6, 5)
    candidates = [(pair, ai.output_limit(pair)) for pair in pairs]
    largest = max((cap for _, cap in candidates), default=0)
    limit = max(0, floor((largest - 1000) / buffered_rate))
    quotes = []
    for length in lengths:
        needed = ceil(length * buffered_rate) + 1000
        pair = next((pair for pair, cap in candidates if cap >= needed), None)
        quote = OutputQuote(needed, limit)
        if pair is not None:
            pricing = pair_pricing(ai, tool, pair, format=format)
            quote = (
                OutputQuote(needed, limit, await samples(pair), "priced")
                if price_available(pricing)
                else OutputQuote(needed, limit, pricing_status="missing_price")
            )
        quotes.append(quote)
    return quotes


async def rates_for_scene(
    store: SceneStore,
    pricing: EstimatePricing,
    *,
    tool: str | None = None,
    own_keys: bool = True,
) -> EstimateRates | None:
    project = store.project
    pair = pricing.pair

    def find_measurements(
        runs: Subquery, receipts: Subquery
    ) -> Select[str, dict[str, Any], UUID]:
        query = (
            select(runs.c.tool, runs.c.manifest, receipts.c.id)
            .select_from(receipts.join(runs, receipts.c.action_id == runs.c.action_id))
            .order_by(
                case((runs.c.tool.in_(SCENE_RUN_TOOLS), 0), else_=1),
                receipts.c.created_at.desc(),
                receipts.c.id.desc(),
            )
            .limit(100)
        )
        return cast(Select[str, dict[str, Any], UUID], query)

    rows = await read_from_visible(
        store.session,
        find_measurements,
        project_runs(store.session, project.owner_id, project.id).visible_rows(
            AssistRun.manifest["measurements"].as_string().is_not(None),
            *((AssistRun.tool == tool,) if tool is not None else ()),
        ),
        calls(store.session, project.owner_id).visible_rows(
            ModelCall.project_id == project.id,
            ModelCall.provider == pair.provider,
            ModelCall.model == pair.model,
            ModelCall.status == "ok",
            ModelCall.usage_complete.is_(True),
            *((ModelCall.credential_id.is_not(None),) if own_keys else ()),
        ),
    )
    measurements: dict[UUID, tuple[str, CallMeasurement]] = {}
    for run_tool, manifest, call_id in rows:
        for value in manifest.get("measurements", []):
            try:
                sample = CallMeasurement.model_validate(value)
            except ValidationError:
                continue
            if sample.call_id == call_id:
                measurements[call_id] = (run_tool, sample)
                break
    if not measurements:
        return None

    quantities: dict[UUID, dict[str, int]] = defaultdict(dict)
    for row in await usage(store.session, project.owner_id).list(
        limit=None, extra=(UsageEvent.call_id.in_(measurements),)
    ):
        quantities[row.call_id][row.unit] = row.quantity
    scenes: list[RateSample] = []
    outlines: list[RateSample] = []
    for call_id, (run_tool, sample) in measurements.items():
        units = quantities[call_id]
        input_tokens = sum(
            units.get(unit, 0)
            for unit in ("token_in", "token_cache_write", "token_cache_read")
        )
        output_tokens = units.get("token_out", 0)
        if not input_tokens or not output_tokens:
            continue
        observed = RateSample(
            run_tool,
            Fraction(input_tokens, sample.input_characters),
            Fraction(output_tokens, sample.output_characters),
            sample.output_characters,
            sample.target_output_characters,
            sample.cut_short if sample.cut_short is not None else output_tokens >= 8192,
        )
        (scenes if run_tool in SCENE_RUN_TOOLS else outlines).append(observed)
    samples = scenes or outlines
    if not samples:
        return None
    return EstimateRates(
        source="scene_calls" if scenes else "outline_runs",
        samples=tuple(samples),
        prices=pricing.prices,
        cache_prefix=pricing.cache_prefix,
    )


async def plan_request(
    ai: AiRouter,
    store: SceneStore,
    payer: Payer,
    tool: str,
    tier: Tier,
    role: str | None,
    request: TextRequest,
    target: int | None = None,
) -> PlannedCall:
    pairs, _ = await ai.candidates(
        store.session, store.project.owner_id, payer, tier, role
    )
    samples: list[RateSample] = []
    for pair in {(pair.provider, pair.model): pair for pair in pairs}.values():
        rates = await rates_for_scene(
            store,
            EstimatePricing(pair, {}, False),
            tool=tool,
            own_keys=False,
        )
        if rates is not None:
            samples.extend(rates.samples)
    expected = None
    if samples:
        system = request.system_block()
        size = (len(system.content) if system is not None else 0) + sum(
            len(message.content) for message in request.messages
        )
        inputs = [ceil(sample.input_rate * size) for sample in samples]
        outputs = [
            ceil(
                sample.output_rate
                * target
                * sample.output_characters
                / sample.target_output_characters
            )
            if target and sample.target_output_characters
            else ceil(sample.output_rate * sample.output_characters)
            for sample in samples
        ]
        expected = Expected(min(inputs), max(inputs), min(outputs), max(outputs))
    return PlannedCall.of(tier, role, request, expected)


def estimate_cost(
    preview: ContextSizePreview,
    rates: EstimateRates,
    tool: SceneRunTool,
    output_characters: int,
    output_cap: int,
) -> SceneCostEstimate | None:
    if not preview.available:
        return None
    samples = rates.samples
    outputs = [row.output_characters for row in samples if row.tool == tool]
    low_characters: int | Fraction
    if tool == "scene_approaches":
        outputs = outputs or [row.output_characters for row in samples]
        low_characters, high_characters = min(outputs), max(outputs)
    else:
        comparable = [row for row in samples if row.tool == tool]
        deviations = [
            row.output_characters - row.target_output_characters
            for row in comparable
            if row.target_output_characters is not None
        ]
        completion = min(
            (
                Fraction(row.output_characters, row.target_output_characters)
                for row in comparable
                if row.target_output_characters is not None and not row.cut_short
            ),
            default=Fraction(1),
        )
        low_characters = min(Fraction(1), completion) * output_characters
        old_length = max(
            (
                row.output_characters
                for row in comparable
                if row.target_output_characters is None
            ),
            default=0,
        )
        high_characters = max(
            output_characters + max(0, max(deviations, default=0)), old_length
        )
    ends = []
    for input_rate, output_rate, characters, choose, cache_price in (
        (
            min(row.input_rate for row in samples),
            min(row.output_rate for row in samples),
            low_characters,
            min,
            rates.prices.get("token_cache_read"),
        ),
        (
            max(row.input_rate for row in samples),
            max(row.output_rate for row in samples),
            high_characters,
            max,
            rates.prices.get("token_cache_write"),
        ),
    ):
        output = line_cost(
            min(output_cap, ceil(output_rate * characters)),
            rates.prices.get("token_out"),
        )
        if output is None:
            return None
        cold_run = cached_run = 0
        for per_call in preview.per_call_characters:
            common = ceil(input_rate * preview.common_characters)
            individual = ceil(input_rate * per_call)
            cold = line_cost(
                ceil(input_rate * (preview.common_characters + per_call)),
                rates.prices.get("token_in"),
            )
            if cold is None:
                return None
            cold_run += cold
            if rates.cache_prefix:
                cached = line_cost(common, cache_price)
                ordinary = line_cost(individual, rates.prices.get("token_in"))
                if cached is None or ordinary is None:
                    return None
                cached_run += ordinary + cached
        input_cost = choose(cold_run, cached_run) if rates.cache_prefix else cold_run
        ends.append(input_cost + output * len(preview.per_call_characters))
    return SceneCostEstimate(
        source=rates.source,
        low_usd=nusd_to_usd_str(ends[0]),
        high_usd=nusd_to_usd_str(ends[1]),
        measured_calls=len(samples),
    )
