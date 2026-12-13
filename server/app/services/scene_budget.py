import hmac
import json
from dataclasses import dataclass
from decimal import Decimal
from secrets import token_bytes
from uuid import UUID

from sqlalchemy.orm import load_only

from app.ai.metering import calls
from app.ai.usage_totals import CostTotals, action_cost_totals, call_cost_total
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import AssistRun, ModelCall, Scene
from app.db.types import nusd_to_usd_str, usd_to_nusd
from app.services.assist.context import run_scene_filter
from app.services.assist.runs import (
    ACTIVE,
    CONFIRMATION_RECEIPT,
    confirmation_receipt,
    project_runs,
)
from app.services.scene_context_data import ScenePricingStatus
from app.services.scene_data import Writing
from app.services.scenes import SceneStore

CONFIRMATION_KEY = token_bytes(32)
CONFIRMATION_SECONDS = 300
MAX_BUDGET = (1 << 63) - 1


@dataclass(frozen=True)
class SceneSpend:
    totals: CostTotals
    active_runs: int
    run_ids: tuple[str, ...]

    def fields(self, *, pricing_status: ScenePricingStatus) -> dict[str, object]:
        return {
            "known_cost_usd": nusd_to_usd_str(self.totals.known_nusd),
            "unknown_cost_calls": self.totals.unknown_cost_calls,
            "active_runs": self.active_runs,
            "budget_unreliable": pricing_status != "priced"
            or bool(self.totals.unknown_cost_calls),
            "price_unavailable": pricing_status == "missing_price",
            "pricing_status": pricing_status,
        }


def project_budget(settings: Writing) -> int:
    return usd_to_nusd(Decimal(settings.scene_budget_usd))


def budget_limit(scene: Scene, settings: Writing) -> int:
    return max(scene.budget_nusd or 0, project_budget(settings))


async def scene_spend(
    store: SceneStore, scene_id: UUID, *, excluding: UUID | None = None
) -> SceneSpend:
    rows = await project_runs(
        store.session, store.project.owner_id, store.project.id, include_erased=True
    ).list(
        limit=None,
        extra=(run_scene_filter(scene_id),),
        options=(
            load_only(
                AssistRun.id,
                AssistRun.action_id,
                AssistRun.anchor,
                AssistRun.status,
                AssistRun.manifest,
                raiseload=True,
            ),
        ),
    )
    relevant = [row for row in rows if row.id != excluding]
    owner = store.project.owner_id
    solo = [row.action_id for row in relevant if "scene_ids" not in row.anchor]
    totals = await action_cost_totals(store.session, owner, solo)
    batch = {row.action_id: row for row in relevant if "scene_ids" in row.anchor}
    batch_calls = (
        await calls(store.session, owner).list(
            limit=None,
            extra=(ModelCall.action_id.in_(batch),),
            options=(
                load_only(
                    ModelCall.id, ModelCall.action_id, ModelCall.attempt, raiseload=True
                ),
            ),
        )
        if batch
        else []
    )
    attempts_recorded = {(call.action_id, call.attempt) for call in batch_calls}
    call_ids = []
    for call in batch_calls:
        mapping = batch[call.action_id].anchor.get("attempt_scenes")
        if isinstance(mapping, dict) and mapping.get(str(call.attempt)) == str(
            scene_id
        ):
            call_ids.append(call.id)
    spend = sum(totals.values(), CostTotals()) + await call_cost_total(
        store.session, owner, call_ids
    )
    active = [row for row in relevant if row.status in ACTIVE]
    unknown_pending = 0
    for row in active:
        pending = row.manifest.get("pending_attempt")
        previous = totals.get(row.action_id, CostTotals()).call_count
        if isinstance(pending, dict) and type(number := pending.get("number")) is int:
            if row.action_id in batch:
                mapping = row.anchor.get("attempt_scenes")
                unknown_pending += (
                    isinstance(mapping, dict)
                    and mapping.get(str(number)) == str(scene_id)
                    and (row.action_id, number) not in attempts_recorded
                )
            else:
                unknown_pending += number > previous
    return SceneSpend(
        spend + CostTotals(unknown_cost_calls=unknown_pending),
        len(active),
        tuple(sorted(str(row.id) for row in relevant)),
    )


def signature(timestamp: int, snapshot: dict[str, object]) -> str:
    message = json.dumps([timestamp, snapshot], sort_keys=True).encode("utf-8")
    return f"{timestamp}.{hmac.digest(CONFIRMATION_KEY, message, 'sha256').hex()}"


async def confirm_screenplay_budget(
    store: SceneStore,
    writing: Writing,
    run: AssistRun,
    scenes: list[tuple[Scene, str]],
    confirmation: str | None,
    skip_over_budget: bool,
    pricing_status: ScenePricingStatus,
    *,
    selection: list[str],
    no_room: list[dict[str, object]],
    skip_no_room: bool,
) -> set[UUID]:
    increment = project_budget(writing)
    limits: dict[UUID, int | None] = {}
    questions = []
    snapshots = []
    unknown_cost_calls = 0
    for scene, context_digest in scenes:
        spend = await scene_spend(store, scene.id, excluding=run.id)
        unknown_cost_calls += spend.totals.unknown_cost_calls
        limit = budget_limit(scene, writing)
        fields = {
            "scene_id": str(scene.id),
            "budget_usd": nusd_to_usd_str(limit),
            **spend.fields(pricing_status=pricing_status),
        }
        snapshots.append(
            {
                **fields,
                "revision": scene.revision,
                "context": context_digest,
                "run_ids": spend.run_ids,
            }
        )
        if not increment or spend.totals.known_nusd >= limit:
            new = (
                min(MAX_BUDGET, spend.totals.known_nusd + increment)
                if increment
                else None
            )
            limits[scene.id] = new
            questions.append(
                {
                    **fields,
                    "new_budget_usd": nusd_to_usd_str(new) if new is not None else None,
                }
            )
    if not questions and not no_room:
        if confirmation is not None:
            raise AppError("scenes.budget_confirmation_stale", 409)
        return set()
    now = int(utc_now().timestamp())
    snapshot: dict[str, object] = {
        "owner": str(run.owner_id),
        "project": str(run.project_id),
        "tool": run.tool,
        "session": str(run.session_id),
        "writing_revision": writing.revision,
        "increment": increment,
        "scenes": snapshots,
        "selection": selection,
        "no_room": no_room,
    }
    if confirmation is not None:
        timestamp = int(confirmation.split(".", 1)[0])
        if (
            (not no_room or skip_no_room)
            and 0 <= now - timestamp <= CONFIRMATION_SECONDS
            and hmac.compare_digest(confirmation, signature(timestamp, snapshot))
        ):
            if not skip_over_budget:
                for scene_id, new_limit in limits.items():
                    if new_limit is not None:
                        await store.set_budget(scene_id, new_limit)
            await project_runs(store.session, run.owner_id, run.project_id).update(
                run.id,
                manifest={
                    **run.manifest,
                    CONFIRMATION_RECEIPT: confirmation_receipt(confirmation),
                },
            )
            return set(limits) if skip_over_budget else set()
    suffixes = []
    budget_code = "scenes.screenplay_budget_reached"
    if no_room and questions:
        suffixes.append(budget_code)
    if not increment and questions:
        suffixes.append("scenes.budget_every_run")
    if unknown_cost_calls:
        suffixes.append("scenes.budget_unknown_calls")
    if pricing_status == "missing_price":
        suffixes.append("scenes.budget_no_price")
    elif pricing_status == "no_usable_key":
        suffixes.append("scenes.budget_no_usable_key")
    raise AppError(
        "scenes.adaptation_no_room" if no_room else budget_code,
        409,
        {
            "scenes": questions,
            "no_room": no_room,
            "confirmation": signature(now, snapshot),
            "budget_every_run": not increment,
            "unknown_cost_calls": unknown_cost_calls,
        },
        message_suffixes=tuple(suffixes),
    )


async def confirm_scene_budget(
    store: SceneStore,
    scene: Scene,
    writing: Writing,
    run: AssistRun,
    confirmation: str | None,
    context_digest: str,
    *,
    pricing_status: ScenePricingStatus,
) -> None:
    # This is run admission under the same project lock that serializes enqueue.
    spend = await scene_spend(store, scene.id, excluding=run.id)
    limit = budget_limit(scene, writing)
    increment = project_budget(writing)
    if increment and spend.totals.known_nusd < limit:
        if confirmation is not None:
            raise AppError("scenes.budget_confirmation_stale", 409)
        return
    now = int(utc_now().timestamp())
    new_limit = (
        min(MAX_BUDGET, spend.totals.known_nusd + increment) if increment else None
    )
    fields = spend.fields(pricing_status=pricing_status)
    snapshot: dict[str, object] = {
        "owner": str(run.owner_id),
        "project": str(run.project_id),
        "scene": str(scene.id),
        "scene_revision": scene.revision,
        "writing_revision": writing.revision,
        "tool": run.tool,
        "input": run.input,
        "context": context_digest,
        "session": str(run.session_id),
        "run_ids": spend.run_ids,
        "budget": limit,
        "increment": increment,
        **fields,
    }
    if confirmation is not None:
        timestamp = int(confirmation.split(".", 1)[0])
        if 0 <= now - timestamp <= CONFIRMATION_SECONDS and hmac.compare_digest(
            confirmation, signature(timestamp, snapshot)
        ):
            if new_limit is not None:
                await store.set_budget(scene.id, new_limit)
            await project_runs(store.session, run.owner_id, run.project_id).update(
                run.id,
                manifest={
                    **run.manifest,
                    CONFIRMATION_RECEIPT: confirmation_receipt(confirmation),
                },
            )
            return
    message_suffixes = [
        "scenes.budget_new_limit" if increment else "scenes.budget_every_run"
    ]
    if spend.totals.unknown_cost_calls:
        message_suffixes.append("scenes.budget_unknown_calls")
    if pricing_status == "missing_price":
        message_suffixes.append("scenes.budget_no_price")
    elif pricing_status == "no_usable_key":
        message_suffixes.append("scenes.budget_no_usable_key")
    raise AppError(
        "scenes.budget_reached",
        409,
        {
            **fields,
            "budget_usd": nusd_to_usd_str(limit),
            "new_budget_usd": nusd_to_usd_str(new_limit)
            if new_limit is not None
            else None,
            "confirmation": signature(now, snapshot),
        },
        message_suffixes=tuple(message_suffixes),
    )
