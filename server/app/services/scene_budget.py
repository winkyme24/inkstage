import hmac
import json
from dataclasses import dataclass
from decimal import Decimal
from secrets import token_bytes
from uuid import UUID

from sqlalchemy.orm import load_only

from app.ai.usage_totals import CostTotals, action_cost_totals
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import AssistRun, Scene
from app.db.types import nusd_to_usd_str, usd_to_nusd
from app.services.assist.runs import ACTIVE, project_runs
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

    def fields(self) -> dict[str, object]:
        return {
            "known_cost_usd": nusd_to_usd_str(self.totals.known_nusd),
            "unknown_cost_calls": self.totals.unknown_cost_calls,
            "active_runs": self.active_runs,
            "budget_unreliable": bool(self.totals.unknown_cost_calls),
        }


def budget_limit(scene: Scene, settings: Writing) -> int:
    return (
        scene.budget_nusd
        if scene.budget_nusd is not None
        else usd_to_nusd(Decimal(settings.scene_budget_usd))
    )


async def scene_spend(
    store: SceneStore, scene_id: UUID, *, excluding: UUID | None = None
) -> SceneSpend:
    rows = await project_runs(
        store.session, store.project.owner_id, store.project.id, include_erased=True
    ).list(
        limit=None,
        extra=(AssistRun.anchor["scene_id"].as_string() == str(scene_id),),
        options=(
            load_only(
                AssistRun.id,
                AssistRun.action_id,
                AssistRun.status,
                AssistRun.manifest,
                raiseload=True,
            ),
        ),
    )
    relevant = [row for row in rows if row.id != excluding]
    totals = await action_cost_totals(
        store.session, store.project.owner_id, [row.action_id for row in relevant]
    )
    spend = sum(totals.values(), CostTotals())
    active = [row for row in relevant if row.status in ACTIVE]
    unknown_pending = 0
    for row in active:
        pending = row.manifest.get("pending_attempt")
        previous = totals.get(row.action_id, CostTotals()).call_count
        if isinstance(pending, dict) and type(number := pending.get("number")) is int:
            unknown_pending += number > previous
    return SceneSpend(
        spend + CostTotals(unknown_cost_calls=unknown_pending),
        len(active),
        tuple(sorted(str(row.id) for row in relevant)),
    )


def signature(timestamp: int, snapshot: dict[str, object]) -> str:
    message = json.dumps([timestamp, snapshot], sort_keys=True).encode("utf-8")
    return f"{timestamp}.{hmac.digest(CONFIRMATION_KEY, message, 'sha256').hex()}"


async def confirm_scene_budget(
    store: SceneStore,
    scene: Scene,
    writing: Writing,
    run: AssistRun,
    confirmation: str | None,
    context_digest: str,
) -> None:
    # This is run admission under the same project lock that serializes enqueue.
    spend = await scene_spend(store, scene.id, excluding=run.id)
    limit = budget_limit(scene, writing)
    if spend.totals.known_nusd < limit:
        if confirmation is not None:
            raise AppError("scenes.budget_confirmation_stale", 409)
        return
    now = int(utc_now().timestamp())
    increment = usd_to_nusd(Decimal(writing.scene_budget_usd))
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
        **spend.fields(),
    }
    if confirmation is not None:
        timestamp = int(confirmation.split(".", 1)[0])
        if 0 <= now - timestamp <= CONFIRMATION_SECONDS and hmac.compare_digest(
            confirmation, signature(timestamp, snapshot)
        ):
            await store.set_budget(
                scene.id, min(MAX_BUDGET, spend.totals.known_nusd + increment)
            )
            return
    raise AppError(
        "scenes.budget_reached",
        409,
        {
            **spend.fields(),
            "budget_usd": nusd_to_usd_str(limit),
            "confirmation": signature(now, snapshot),
        },
    )
