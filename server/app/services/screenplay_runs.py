from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import pairwise
from typing import Annotated, Self, cast
from uuid import UUID

from pydantic import Field, model_validator

from app.ai.payer import OWN_KEYS, Payer, Quote, choose_payer
from app.ai.router import AiRouter
from app.ai.types import Tier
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
from app.services.assist.runs import AssistService, record_screenplay_selection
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
from app.services.scene_context import (
    CallBlock,
    PreparedScene,
    Prompt,
    scene_context_digest,
)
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
from app.services.scene_estimate import (
    OutputQuote,
    estimate_cost,
    output_quotes,
    plan_request,
)
from app.services.scene_generation import SceneGeneration, scene_request
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from app.services.screenplay_outcomes import ScreenplaySceneOutcome


class ScreenplaySelection(StrictFields):
    scene_ids: Annotated[list[UUID], Field(min_length=1, max_length=10)]
    tier: Tier = "strong"
    payer: str | None = None

    @model_validator(mode="after")
    def unique_scenes(self) -> Self:
        if len(set(self.scene_ids)) != len(self.scene_ids):
            raise ValueError("Scene ids must be unique")
        return self


class ScreenplayScenePreview(StrictFields):
    scene_id: UUID
    source_version_id: UUID
    input_characters: int
    output_cap_tokens: int
    estimate: SceneCostEstimate | None
    known_cost_usd: str
    unknown_cost_calls: int
    unsettled_calls: int
    active_runs: int
    budget_usd: str
    budget_reached: bool


class ScreenplayNoRoom(StrictFields):
    scene_id: UUID
    source_version_id: UUID
    length: int
    limit: int
    needed_output_tokens: int


class ScreenplayPreview(StrictFields):
    context_digest: str
    scenes: list[ScreenplayScenePreview]
    skipped_scene_ids: list[UUID]
    no_room: list[ScreenplayNoRoom]
    calls: int
    output_cap_tokens: int
    estimate: SceneCostEstimate | None
    pricing_status: ScenePricingStatus
    budget_unreliable: bool
    budget_every_run: bool


class PayerScreenplayScene(StrictFields):
    scene_id: UUID
    source_version_id: UUID
    input_characters: int
    output_cap_tokens: int


class PayerScreenplayPreview(StrictFields):
    context_digest: str
    scenes: list[PayerScreenplayScene]
    skipped_scene_ids: list[UUID]
    no_room: list[ScreenplayNoRoom]
    calls: int
    output_cap_tokens: int
    quote: Quote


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
        if not (card.kind == "lore" and card.secret)
        and (
            card.id in cast
            or any(name and name in prose for name in (card.name, *card.aliases))
        )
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
                    context_digest=scene_context_digest((), (call,)),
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


async def quote_screenplay_calls(
    ai: AiRouter,
    store: SceneStore,
    prepared: list[ScreenplayCall],
    tier: Tier,
    payer: Payer | None = None,
) -> tuple[list[tuple[ScreenplayCall, OutputQuote]], list[ScreenplayNoRoom]]:
    lengths = [item.call.output_characters or 0 for item in prepared]
    quotes = await output_quotes(
        ai,
        store,
        "screenplay_adapt",
        lengths,
        tier_override=tier,
        payer=payer,
    )
    available = []
    no_room = []
    for item, length, quote in zip(prepared, lengths, quotes, strict=True):
        if length <= quote.limit:
            available.append((item, quote))
        else:
            assert item.call.source_version_id is not None
            no_room.append(
                ScreenplayNoRoom(
                    scene_id=item.scene.id,
                    source_version_id=item.call.source_version_id,
                    length=length,
                    limit=quote.limit,
                    needed_output_tokens=quote.tokens,
                )
            )
    if no_room and not available:
        raise AppError(
            "scenes.adaptation_no_room",
            409,
            {
                "no_room": [issue.model_dump(mode="json") for issue in no_room],
            },
        )
    return available, no_room


def batch_pricing(
    available: list[tuple[ScreenplayCall, OutputQuote]],
) -> ScenePricingStatus:
    return (
        "missing_price"
        if any(quote.pricing_status == "missing_price" for _, quote in available)
        else "priced"
    )


def batch_digest(
    available: list[tuple[ScreenplayCall, OutputQuote]],
    no_room: list[ScreenplayNoRoom],
    omitted: list[UUID],
    tier: Tier,
) -> str:
    return hash_text(
        wire(
            {
                "calls": [
                    [str(item.scene.id), item.preview.context_digest, quote.tokens]
                    for item, quote in available
                ],
                "no_room": [item.model_dump(mode="json") for item in no_room],
                "omitted": [str(identifier) for identifier in omitted],
                "tier": tier,
            }
        )
    )


async def screenplay_preview(
    store: SceneStore,
    scene_ids: list[UUID],
    prompts: tuple[Prompt, Prompt],
    ai: AiRouter,
    tier: Tier = "strong",
    payer_id: str | None = None,
) -> ScreenplayPreview | PayerScreenplayPreview:
    prepared, omitted = await prepare_screenplay_calls(store, scene_ids, prompts)
    owner = store.project.owner_id
    payer = await choose_payer(store.session, owner, ai.meter.payers, payer_id)
    available, no_room = await quote_screenplay_calls(ai, store, prepared, tier, payer)
    if payer.id != OWN_KEYS:
        plan = []
        payer_scenes = []
        for item, output in available:
            call = item.call
            assert call.source_version_id is not None
            plan.append(
                await plan_request(
                    ai,
                    store,
                    payer,
                    "screenplay_adapt",
                    tier,
                    "screenplay.writer",
                    scene_request("screenplay_adapt", call.blocks, output.tokens),
                    call.output_characters,
                )
            )
            payer_scenes.append(
                PayerScreenplayScene(
                    scene_id=item.scene.id,
                    source_version_id=call.source_version_id,
                    input_characters=item.preview.limit,
                    output_cap_tokens=output.tokens,
                )
            )
        payer_estimate = await ai.estimate(store.session, owner, payer.id, plan)
        return PayerScreenplayPreview(
            context_digest=batch_digest(available, no_room, omitted, tier),
            scenes=payer_scenes,
            skipped_scene_ids=omitted,
            no_room=no_room,
            calls=len(payer_scenes),
            output_cap_tokens=max(
                (item.output_cap_tokens for item in payer_scenes), default=0
            ),
            quote=payer.quote(payer_estimate),
        )
    status = batch_pricing(available)
    writing = Writing.model_validate(store.project.writing, context=STORED_TEXT)
    every_run = project_budget(writing) == 0
    scenes = []
    for item, quote in available:
        scene, call = item.scene, item.call
        assert call.source_version_id is not None and call.output_characters is not None
        spend = await scene_spend(store, scene.id)
        limit = budget_limit(scene, writing)
        scenes.append(
            ScreenplayScenePreview(
                scene_id=scene.id,
                source_version_id=call.source_version_id,
                input_characters=item.preview.limit,
                output_cap_tokens=quote.tokens,
                estimate=estimate_cost(
                    item.preview,
                    quote.rates,
                    "screenplay_adapt",
                    call.output_characters,
                    quote.tokens,
                )
                if quote.rates is not None
                else None,
                known_cost_usd=nusd_to_usd_str(spend.totals.known_nusd),
                unknown_cost_calls=spend.totals.unknown_cost_calls,
                unsettled_calls=spend.totals.unsettled_calls,
                active_runs=spend.active_runs,
                budget_usd=nusd_to_usd_str(limit),
                budget_reached=every_run or spend.totals.known_nusd >= limit,
            )
        )
    estimates = [item.estimate for item in scenes if item.estimate is not None]
    estimate = None
    if estimated := len(estimates):
        # Per-scene estimates still apply if the selected models use different samples.
        if estimated == len(scenes) and all(
            quote.rates is available[0][1].rates for _, quote in available
        ):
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
        context_digest=batch_digest(available, no_room, omitted, tier),
        scenes=scenes,
        skipped_scene_ids=omitted,
        no_room=no_room,
        calls=len(scenes),
        output_cap_tokens=max((quote.tokens for _, quote in available), default=0),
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
    skip_no_room: bool,
    cleanup_remark: str,
    delimiter_remark: str,
    erased_base_remark: str,
    cut_remark: str,
    *,
    expected_context: str | None = None,
    tier: Tier = "strong",
    payer: Payer | None = None,
) -> SceneGeneration:
    selection = anchored_scene_ids(run.anchor)
    prepared, omitted = await prepare_screenplay_calls(
        store, [UUID(value) for value in selection], prompts
    )
    available, no_room = await quote_screenplay_calls(
        assist.ai, store, prepared, tier, payer
    )
    if expected_context is not None and expected_context != batch_digest(
        available, no_room, omitted, tier
    ):
        raise AppError("scenes.submission_changed", 409, {"context_changed": True})
    pricing_status = batch_pricing(available)
    writing = Writing.model_validate(store.project.writing, context=STORED_TEXT)
    if payer is not None and payer.reserves and no_room and not skip_no_room:
        raise AppError(
            "scenes.adaptation_no_room",
            409,
            {
                "no_room": [issue.model_dump(mode="json") for issue in no_room],
            },
        )
    skipped = (
        set()
        if payer is not None and payer.reserves
        else await confirm_screenplay_budget(
            store,
            writing,
            run,
            [
                (
                    item.scene,
                    hash_text(
                        f"{item.call.source_version_id}:{quote.tokens}"
                        + ":"
                        + ":".join(hash_text(part.content) for part in item.call.blocks)
                    ),
                )
                for item, quote in available
            ],
            confirmation,
            skip_over_budget,
            pricing_status,
            selection=selection,
            no_room=[issue.model_dump(mode="json") for issue in no_room],
            skip_no_room=skip_no_room,
        )
    )
    selected = [
        (item, quote) for item, quote in available if item.scene.id not in skipped
    ]
    if not selected:
        raise AppError("scenes.adaptation_no_scenes", 409)
    await record_screenplay_selection(
        store.session,
        run,
        [item.scene.id for item, _ in selected],
        [*omitted, *(issue.scene_id for issue in no_room), *sorted(skipped)],
        [
            ScreenplaySceneOutcome(
                scene_id=identifier,
                outcome=(
                    "left_out"
                    if identifier in omitted
                    else "no_room"
                    if any(identifier == issue.scene_id for issue in no_room)
                    else "over_budget"
                    if identifier in skipped
                    else "pending"
                ),
            )
            for identifier in map(UUID, selection)
        ],
    )
    first, _ = selected[0]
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
        PreparedScene(
            (),
            tuple(
                replace(item.call, output_cap_tokens=quote.tokens)
                for item, quote in selected
            ),
            first.preview,
            trace,
        ),
        cleanup_remark,
        delimiter_remark,
        erased_base_remark,
        adaptation_cut_remark=cut_remark,
        adaptation_tier=tier,
    )
