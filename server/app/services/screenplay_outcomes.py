from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.ownership import OwnedRepository
from app.db.models import AssistRun, Scene, SceneVersion

type ScreenplayOutcome = Literal[
    "pending",
    "running",
    "saved",
    "unfinished",
    "refused",
    "empty",
    "unavailable",
    "failed",
    "cancelled",
    "interrupted",
    "not_started",
    "left_out",
    "no_room",
    "over_budget",
    "skipped",
]


class ScreenplaySceneOutcome(BaseModel):
    scene_id: UUID
    outcome: ScreenplayOutcome
    version_id: UUID | None = None


_outcomes = TypeAdapter(list[ScreenplaySceneOutcome])


def stored_outcomes(run: AssistRun) -> list[ScreenplaySceneOutcome]:
    entries = run.anchor.get("screenplay_outcomes")
    if entries is not None:
        return _outcomes.validate_python(entries)
    # Older runs retained the selection and skip IDs without the skip reasons.
    return [
        ScreenplaySceneOutcome.model_validate(
            {"scene_id": identifier, "outcome": outcome}
        )
        for key, outcome in (("scene_ids", "pending"), ("skipped_scene_ids", "skipped"))
        if isinstance(identifiers := run.anchor.get(key), list)
        for identifier in identifiers
    ]


def with_screenplay_outcome(
    run: AssistRun, scene_id: UUID, outcome: ScreenplayOutcome
) -> dict[str, object]:
    return {
        **run.anchor,
        "screenplay_outcomes": [
            (
                entry.model_copy(update={"outcome": outcome})
                if entry.scene_id == scene_id
                else entry
            ).model_dump(mode="json")
            for entry in stored_outcomes(run)
        ],
    }


async def screenplay_scene_outcomes(
    session: AsyncSession, run: AssistRun
) -> list[ScreenplaySceneOutcome]:
    if run.tool != "screenplay_adapt":
        return []
    entries = stored_outcomes(run)
    identifiers = {entry.scene_id for entry in entries}
    if not identifiers:
        return []
    scenes = await OwnedRepository(
        session,
        Scene,
        run.owner_id,
        (Scene.project_id == run.project_id) & Scene.id.in_(identifiers),
    ).list(limit=None, options=(load_only(Scene.id, raiseload=True),))
    present = {scene.id for scene in scenes}
    versions = await OwnedRepository(
        session,
        SceneVersion,
        run.owner_id,
        (SceneVersion.project_id == run.project_id)
        & (SceneVersion.format == "screenplay")
        & (SceneVersion.run_id == run.id)
        & SceneVersion.scene_id.in_(present),
    ).list(
        limit=None,
        newest_first=True,
        options=(
            load_only(
                SceneVersion.id,
                SceneVersion.scene_id,
                SceneVersion.stop,
                SceneVersion.erased_at,
                raiseload=True,
            ),
        ),
    )
    latest = {version.scene_id: version for version in reversed(versions)}
    attempts = run.anchor.get("attempt_scenes")
    attempted = set(attempts.values()) if isinstance(attempts, dict) else set()
    erased = run.anchor.get("erased_scene_ids")
    unavailable = set(erased) if isinstance(erased, list) else set()
    result = []
    for entry in entries:
        if entry.scene_id not in present:
            continue
        version = latest.get(entry.scene_id)
        outcome = entry.outcome
        identifier = str(entry.scene_id)
        if (
            version is None
            and outcome in {"pending", "empty"}
            and identifier in unavailable
        ):
            outcome = "unavailable"
        if outcome == "pending":
            if version is not None:
                outcome = "unfinished" if version.stop is not None else "saved"
            elif run.status in {"queued", "running"}:
                outcome = "running" if identifier in attempted else "pending"
            elif identifier in attempted and run.status in {
                "failed",
                "interrupted",
                "cancelled",
            }:
                outcome = cast(ScreenplayOutcome, run.status)
            else:
                outcome = "not_started"
        result.append(
            ScreenplaySceneOutcome(
                scene_id=entry.scene_id,
                outcome=outcome,
                version_id=version.id
                if version is not None and version.erased_at is None
                else None,
            )
        )
    return result
