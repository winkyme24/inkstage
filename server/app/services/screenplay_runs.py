from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import pairwise
from typing import Annotated, Self, cast
from uuid import UUID

from pydantic import Field, model_validator

from app.ai.router import AiRouter
from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.models import (
    AssistRun,
    Entity,
    ProjectRule,
    Scene,
    SceneCast,
)
from app.db.types import nusd_to_usd_str, usd_to_nusd
from app.services.assist.context import anchored_scene_ids, entities
from app.services.assist.runs import AssistService, project_runs
from app.services.assist.tools import read_prompt
from app.services.entity_data import CharacterData, EntityKind, StrictFields, parse_data
from app.services.output_data import ScreenplayLayoutSettings
from app.services.output_layouts import OutputLayouts
from app.services.project_settings import ProjectSettings
from app.services.projects import ProjectChildRepository
from app.services.scene_adaptations import SceneAdaptations
from app.services.scene_budget import (
    budget_limit,
    confirm_screenplay_budget,
    project_budget,
    scene_spend,
)
from app.services.scene_context import OUTPUT_CAPS, CallBlock, PreparedScene, Prompt
from app.services.scene_context_data import (
    ContextBlock,
    ContextSizePreview,
    SceneCostEstimate,
    ScenePricingStatus,
)
from app.services.scene_context_limits import block, fit_prefix, wire
from app.services.scene_data import (
    EarlierText,
    SceneContextManifest,
    VersionText,
    Writing,
    hash_text,
)
from app.services.scene_estimate import estimate_cost, rates_for_scene, scene_pricing
from app.services.scene_generation import SceneGeneration
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore


class ScreenplaySelection(StrictFields):
    scene_ids: Annotated[list[UUID], Field(min_length=1, max_length=10)]

    @model_validator(mode="after")
    def unique_scenes(self) -> Self:
        if len(set(self.scene_ids)) != len(self.scene_ids):
            raise ValueError("Scene ids must be unique")
        return self


class ScreenplayScenePreview(StrictFields):
    scene_id: UUID
    source_version_id: UUID
    input_characters: int
    estimate: SceneCostEstimate | None
    known_cost_usd: str
    unknown_cost_calls: int
    active_runs: int
    budget_usd: str
    budget_reached: bool


class ScreenplayPreview(StrictFields):
    scenes: list[ScreenplayScenePreview]
    skipped_scene_ids: list[UUID]
    calls: int
    output_cap_tokens: int
    estimate: SceneCostEstimate | None
    pricing_status: ScenePricingStatus
    budget_unreliable: bool
    budget_every_run: bool


@dataclass(frozen=True)
class ScreenplayCall:
    scene: Scene = field(repr=False)
    call: CallBlock = field(repr=False)
    preview: ContextSizePreview


def screenplay_prompts() -> tuple[Prompt, Prompt]:
    system, tool = (
        read_prompt(name) for name in ("_screenwriter.md", "screenplay_adapt.md")
    )
    return Prompt(int(system[0]), system[1]), Prompt(int(tool[0]), tool[1])


def public_description(entity: Entity) -> str:
    data = parse_data(cast(EntityKind, entity.kind), entity.data, from_storage=True)
    if isinstance(data, CharacterData):
        description = next(
            (value for value in data.persona.model_dump().values() if value), ""
        )
    else:
        description = getattr(data, "description", None) or ""
    return " ".join(str(description).split())


def people_block(
    cards: list[Entity], cast: set[UUID], prose: str
) -> tuple[str, dict[UUID, int]]:
    matches = [
        card
        for card in cards
        if card.id in cast
        or any(name and name in prose for name in (card.name, *card.aliases))
    ]
    matches.sort(key=lambda card: card.id not in cast)
    people: list[dict[str, object]] = []
    descriptions = []
    sent = {}
    for card in matches:
        entry: dict[str, object] = {
            "name": card.name,
            "aliases": card.aliases,
            "public": "",
        }
        if len(wire([*people, entry])) <= 4000:
            people.append(entry)
            descriptions.append(public_description(card))
            sent[card.id] = card.revision
    for entry, description in zip(people, descriptions, strict=True):

        def fits(text: str, entry: dict[str, object] = entry) -> bool:
            entry["public"] = text
            return len(wire(people)) <= 4000

        entry["public"] = fit_prefix(description, fits)
    return block("PEOPLE", people), sent


async def prepare_screenplay_calls(
    store: SceneStore,
    scene_ids: list[UUID],
    prompts: tuple[Prompt, Prompt],
    *,
    revision: CallBlock | None = None,
) -> tuple[list[ScreenplayCall], list[UUID]]:
    project = store.project
    selected = [await store.live.get(identifier) for identifier in scene_ids]
    layout = await OutputLayouts(store.session, project).get("screenplay")
    settings = layout.settings
    assert isinstance(settings, ScreenplayLayoutSettings)
    omitted = {
        mark.scene_id for mark in layout.marks if mark.left_out and revision is None
    }
    rows = [scene for scene in selected if scene.id not in omitted]
    missing = [
        str(scene.id)
        for scene in rows
        if scene.chosen_version_id is None and revision is None
    ]
    if missing:
        raise AppError("scenes.adaptation_no_prose", 409, {"scene_ids": missing})
    placed = [
        scene for scene in await store.list_scenes() if scene.narrative_pos is not None
    ]
    previous = {right.id: left.id for left, right in pairwise(placed)}
    cards = await entities(store.session, project).list(limit=None)
    cast_rows = await ProjectChildRepository(
        store.session,
        SceneCast,
        project,
        SceneCast.scene_id.in_([scene.id for scene in rows]),
    ).list(limit=None)
    rules = await ProjectChildRepository(
        store.session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
    ).list(limit=None)
    project_settings = ProjectSettings.from_storage(project.settings)
    project_block = block(
        "PROJECT",
        {
            "theme": project_settings.theme,
            "genres": project_settings.genres,
            "genre_other": project_settings.genre_other,
            "tags": project_settings.tags,
            "writing_language": project.writing_language,
        },
    )
    rule_block = block(
        "RULES", [{"text": row.text, "applies_to": row.applies_to} for row in rules]
    )
    style_settings = {
        "kind": settings.screenplay_kind.replace("_", " "),
        "voice_over_allowed": settings.allow_voice_over,
    }
    style_notes = fit_prefix(
        settings.adaptation_notes,
        lambda notes: len(wire({**style_settings, "notes": notes})) <= 2000,
    )
    style = block("SCREEN STYLE", {**style_settings, "notes": style_notes})
    system, prompt = prompts
    result = []
    adaptations = SceneAdaptations(store.session, project)
    screenplay = SceneVersions(store, "screenplay")
    prose_store = SceneVersions(store, "prose")
    for scene in rows:
        source_id = None
        instruction: tuple[str, ...]
        if revision is None:
            source_id = scene.chosen_version_id
            assert source_id is not None
            base = await prose_store.get_version(scene.id, source_id)
            prose = VersionText.model_validate(base.content, context=STORED_TEXT).text
            instruction = (block("PROSE", prose), prompt.text)
        else:
            prose = revision.base_text or ""
            instruction = (revision.block.content,)
        people, card_revisions = people_block(
            cards,
            {row.character_id for row in cast_rows if row.scene_id == scene.id},
            prose,
        )
        before = ""
        before_meta = None
        if preceding := previous.get(scene.id):
            adapted = await adaptations.get(preceding)
            if adapted is not None and adapted.chosen_version_id is not None:
                prior = await screenplay.get_version(
                    preceding, adapted.chosen_version_id
                )
                before = VersionText.model_validate(
                    prior.content, context=STORED_TEXT
                ).text[-1500:]
                before_meta = EarlierText(version_id=prior.id, characters=len(before))
        blocks = tuple(
            ContextBlock(number, content)
            for number, content in enumerate(
                (
                    system.text,
                    project_block,
                    rule_block,
                    style,
                    people,
                    block("BEFORE", before),
                    *instruction,
                )
            )
        )
        call = replace(
            revision or CallBlock(blocks[-1]),
            output_characters=max(1, len(prose)),
            scene_id=scene.id if revision is None else None,
            source_version_id=source_id,
            screenplay=True,
            blocks=blocks,
            trace=SceneContextManifest(
                scene_revision=scene.revision,
                context_size="standard",
                entity_revisions=card_revisions,
                rule_ids=[rule.id for rule in rules],
                screenplay_before=before_meta,
                style_hash=hash_text(style),
                prompt_versions=[system.version, prompt.version],
            ),
        )
        characters = sum(len(part.content) for part in blocks)
        result.append(
            ScreenplayCall(
                scene,
                call,
                ContextSizePreview(
                    context_size="standard",
                    available=True,
                    common_characters=0,
                    limit=characters,
                    common_blocks=[],
                    per_call_characters=[characters],
                    cut_details=[],
                    pov_shortened=False,
                ),
            )
        )
    return result, [scene.id for scene in selected if scene.id in omitted]


async def screenplay_preview(
    store: SceneStore,
    scene_ids: list[UUID],
    prompts: tuple[Prompt, Prompt],
    ai: AiRouter,
) -> ScreenplayPreview:
    prepared, omitted = await prepare_screenplay_calls(store, scene_ids, prompts)
    pricing, status = await scene_pricing(ai, store, "screenplay_adapt")
    rates = await rates_for_scene(store, pricing) if pricing is not None else None
    writing = Writing.model_validate(store.project.writing, context=STORED_TEXT)
    every_run = project_budget(writing) == 0
    scenes = []
    for item in prepared:
        scene, call = item.scene, item.call
        assert call.source_version_id is not None and call.output_characters is not None
        spend = await scene_spend(store, scene.id)
        limit = budget_limit(scene, writing)
        scenes.append(
            ScreenplayScenePreview(
                scene_id=scene.id,
                source_version_id=call.source_version_id,
                input_characters=item.preview.limit,
                estimate=estimate_cost(
                    item.preview,
                    rates,
                    "screenplay_adapt",
                    call.output_characters,
                    OUTPUT_CAPS["screenplay_adapt"],
                )
                if rates is not None
                else None,
                known_cost_usd=nusd_to_usd_str(spend.totals.known_nusd),
                unknown_cost_calls=spend.totals.unknown_cost_calls,
                active_runs=spend.active_runs,
                budget_usd=nusd_to_usd_str(limit),
                budget_reached=every_run or spend.totals.known_nusd >= limit,
            )
        )
    estimates = [item.estimate for item in scenes if item.estimate is not None]
    estimate = None
    if estimated := len(estimates):
        if estimated == len(scenes):
            estimate = SceneCostEstimate(
                source=estimates[0].source,
                measured_calls=estimates[0].measured_calls,
                low_usd=nusd_to_usd_str(
                    sum(usd_to_nusd(Decimal(item.low_usd)) for item in estimates)
                ),
                high_usd=nusd_to_usd_str(
                    sum(usd_to_nusd(Decimal(item.high_usd)) for item in estimates)
                ),
            )
    return ScreenplayPreview(
        scenes=scenes,
        skipped_scene_ids=omitted,
        calls=len(scenes),
        output_cap_tokens=OUTPUT_CAPS["screenplay_adapt"],
        estimate=estimate,
        pricing_status=status,
        budget_unreliable=status != "priced"
        or any(item.unknown_cost_calls for item in scenes),
        budget_every_run=every_run,
    )


async def prepare_screenplay_generation(
    assist: AssistService,
    store: SceneStore,
    run: AssistRun,
    prompts: tuple[Prompt, Prompt],
    confirmation: str | None,
    skip_over_budget: bool,
    cleanup_remark: str,
    delimiter_remark: str,
    erased_base_remark: str,
) -> SceneGeneration:
    prepared, omitted = await prepare_screenplay_calls(
        store, [UUID(value) for value in anchored_scene_ids(run.anchor)], prompts
    )
    _, pricing_status = await scene_pricing(assist.ai, store, "screenplay_adapt")
    writing = Writing.model_validate(store.project.writing, context=STORED_TEXT)
    skipped = await confirm_screenplay_budget(
        store,
        writing,
        run,
        [
            (
                item.scene,
                hash_text(
                    str(item.call.source_version_id)
                    + ":"
                    + ":".join(hash_text(part.content) for part in item.call.blocks)
                ),
            )
            for item in prepared
        ],
        confirmation,
        skip_over_budget,
        pricing_status,
    )
    selected = [item for item in prepared if item.scene.id not in skipped]
    if not selected:
        raise AppError("scenes.adaptation_no_scenes", 409)
    await project_runs(store.session, run.owner_id, run.project_id).update(
        run.id,
        anchor={
            "scene_ids": [str(item.scene.id) for item in selected],
            "skipped_scene_ids": [
                str(scene_id) for scene_id in [*omitted, *sorted(skipped)]
            ],
        },
    )
    first = selected[0]
    trace = first.call.trace
    assert trace is not None
    return SceneGeneration(
        assist,
        run.owner_id,
        run.project_id,
        run.id,
        first.scene.id,
        run.action_id,
        "screenplay_adapt",
        PreparedScene((), tuple(item.call for item in selected), first.preview, trace),
        cleanup_remark,
        delimiter_remark,
        erased_base_remark,
    )
