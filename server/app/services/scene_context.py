from collections.abc import Callable
from dataclasses import dataclass, field
from typing import cast
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.orm import load_only

from app.ai.router import AiRouter
from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.models import (
    AssistItem,
    Entity,
    OutlineNode,
    ProjectRule,
    Scene,
    SceneVersion,
)
from app.db.types import nusd_to_usd_str
from app.services.assist.context import walk
from app.services.assist.runs import project_runs
from app.services.assist.tools import read_prompt
from app.services.entities import references
from app.services.entity_data import (
    CharacterData,
    EntityData,
    EntityKind,
    ItemData,
    PlaceData,
    character_brief,
    invalid_field,
    parse_data,
)
from app.services.outline import OutlineStore, outline_tree
from app.services.project_settings import ProjectSettings
from app.services.projects import ProjectChildRepository
from app.services.scene_budget import budget_limit, project_budget, scene_spend
from app.services.scene_context_data import (
    ContextBlock,
    ContextBlockSize,
    ContextPreview,
    ContextRequest,
    ContextSizePreview,
    SceneRunTool,
    SceneTool,
)
from app.services.scene_context_limits import (
    LIMITS,
    Excerpt,
    Neighbours,
    Packed,
    RenderedCard,
    block,
    cast_block,
    earlier_block,
    fit_prefix,
    map_block,
    surroundings_block,
    wire,
)
from app.services.scene_data import (
    PROSE_LIMIT,
    ContextCut,
    EarlierText,
    Flavour,
    SceneBrief,
    SceneContextManifest,
    SceneLength,
    Size,
    Writing,
    hash_text,
)
from app.services.scene_estimate import (
    estimate_cost,
    rates_for_scene,
    revise_quote,
    scene_pricing,
)
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore, check_revision

OUTPUT_CAPS: dict[SceneRunTool, int] = {
    "scene_approaches": 2048,
    "scene_write": 8192,
    "scene_revise": 8192,
    "scene_continue": 8192,
}
CACHE_MARKS = {3, 4, 5, 8}
SCENE_NOTES_LIMIT = 4000


@dataclass(frozen=True)
class Prompt:
    version: int
    text: str = field(repr=False)


def load_scene_prompts() -> dict[str, Prompt]:
    names = ["_planner", "_writer", "_screenwriter", "screenplay_adapt", *OUTPUT_CAPS]
    result = {}
    for name in names:
        version, text = read_prompt(f"{name}.md")
        result[name] = Prompt(int(version), text)
    return result


@dataclass(frozen=True)
class CallBlock:
    block: ContextBlock
    approach_item_id: UUID | None = None
    instruction_hash: str | None = None
    base_version_id: UUID | None = None
    title: str | None = field(default=None, repr=False)
    flavour: Flavour | None = None
    output_characters: int | None = None
    output_cap_tokens: int | None = None
    scene_id: UUID | None = None
    source_version_id: UUID | None = None
    screenplay: bool = False
    blocks: tuple[ContextBlock, ...] = field(default=(), repr=False)
    trace: SceneContextManifest | None = None
    base_text: str | None = field(default=None, repr=False)


def scene_context_digest(
    common: tuple[ContextBlock, ...], calls: tuple[CallBlock, ...]
) -> str:
    return hash_text(
        ":".join(hash_text(block.content) for block in common)
        + ":"
        + ":".join(
            hash_text(block.content)
            for call in calls
            for block in call.blocks or (call.block,)
        )
    )


@dataclass(frozen=True)
class PreparedScene:
    common: tuple[ContextBlock, ...] = field(repr=False)
    calls: tuple[CallBlock, ...] = field(repr=False)
    preview: ContextSizePreview
    trace: SceneContextManifest

    def blocks_for_call(self, index: int) -> tuple[ContextBlock, ...]:
        call = self.calls[index]
        return call.blocks or (*self.common, call.block)

    def manifest_for_call(self, index: int) -> SceneContextManifest:
        call = self.calls[index]
        trace = call.trace or self.trace
        return trace.model_copy(
            update={
                "approach_item_id": call.approach_item_id,
                "instruction_hash": call.instruction_hash,
                "base_version_id": call.base_version_id,
            }
        )


@dataclass(frozen=True)
class ContextSource:
    scene: Scene = field(repr=False)
    writing: Writing = field(repr=False)
    settings: ProjectSettings = field(repr=False)
    writing_language: str
    brief: SceneBrief = field(repr=False)
    pov: str | None = field(repr=False)
    place: str | None = field(repr=False)
    rules: list[ProjectRule] = field(repr=False)
    tree: list[tuple[OutlineNode, int]] = field(repr=False)
    cards: list[RenderedCard] = field(repr=False)
    wide_cards: list[RenderedCard] = field(repr=False)
    nearby: Neighbours = field(repr=False)
    earlier: list[Excerpt] = field(repr=False)
    older_omitted: list[UUID]
    picks: list[Excerpt] = field(repr=False)
    next_excerpt: Excerpt | None = field(repr=False)
    reveals: list[tuple[UUID, str, str]] = field(repr=False)


def outline_neighbours(
    tree: list[tuple[OutlineNode, int]], own_ids: set[UUID]
) -> Neighbours:
    by_id = {node.id: node for node, _ in tree}
    own = tuple(node for node, _ in tree if node.id in own_ids)
    descendants = set(own_ids)
    children = []
    for node, _ in tree:
        if node.parent_id in descendants:
            descendants.add(node.id)
            if node.id not in own_ids:
                children.append(node)
    ancestors: dict[UUID, OutlineNode] = {}
    for node in own:
        parent_id = node.parent_id
        while parent_id is not None and parent_id in by_id:
            parent = by_id[parent_id]
            if parent.id not in descendants:
                ancestors[parent.id] = parent
            parent_id = parent.parent_id
    # Unplaced outline nodes have no earlier or later neighbour.
    placed = [node for node, _ in tree if node.position is not None]
    owned = [index for index, node in enumerate(placed) if node.id in descendants]
    linked = [index for index, node in enumerate(placed) if node.id in own_ids]
    upstream = placed[: owned[0]][::-1] if owned else []
    downstream = placed[owned[-1] + 1 :] if owned else []
    between = (
        tuple(
            node
            for node in placed[linked[0] + 1 : linked[-1]]
            if node.id not in descendants and node.id not in ancestors
        )
        if linked
        else ()
    )
    return Neighbours(
        own,
        tuple(children),
        tuple(node for node in upstream if node.id not in ancestors),
        tuple(node for node in downstream if node.pinned),
        tuple(node for node in downstream if node.state == "fixed" and not node.pinned),
        tuple(ancestors.values()),
        between,
    )


def writer_card(
    entity: Entity,
    data: EntityData,
    names: dict[UUID, str],
) -> dict[str, object]:
    fields = data.model_dump(
        mode="json",
        exclude_none=True,
        exclude_defaults=True,
        exclude={"relations", "parent_place_id", "initial_holder_id", "schema_version"},
    )
    if isinstance(data, CharacterData) and data.relations:
        fields["relations"] = [
            {"name": name, "label": relation.label}
            for relation in data.relations
            if (name := names.get(relation.entity_id)) is not None
        ]
    if isinstance(data, PlaceData) and data.parent_place_id is not None:
        fields["parent_place"] = names.get(data.parent_place_id)
    if isinstance(data, ItemData) and data.initial_holder_id is not None:
        fields["initial_holder"] = names.get(data.initial_holder_id)
    return {
        "kind": entity.kind,
        "name": entity.name,
        **({"aliases": entity.aliases} if entity.aliases else {}),
        **({"summary": entity.summary} if entity.summary else {}),
        "data": fields,
        **({"secret": True} if entity.secret else {}),
    }


async def scene_excerpts(
    store: SceneStore,
    placed: list[Scene],
    before: list[Scene],
    next_scene: Scene | None,
    picked_ids: list[UUID],
) -> tuple[list[Excerpt], list[UUID], list[Excerpt], Excerpt | None]:
    preceding = {row.id: row for row in before}
    picked: list[Scene] = []
    for identifier in picked_ids:
        await store.live.get(identifier)
        if (row := preceding.get(identifier)) is None or row.chosen_version_id is None:
            raise invalid_field(
                "body.earlier_scene_ids", "scene_earlier_choice_required"
            )
        picked.append(row)
    near = [
        row
        for row in reversed(before)
        if row.id not in picked_ids and row.chosen_version_id is not None
    ]
    candidates = near + picked + ([next_scene] if next_scene is not None else [])
    chosen_ids = {row.chosen_version_id for row in candidates if row.chosen_version_id}
    if not chosen_ids:
        return [], [], [], None
    versions = ProjectChildRepository(
        store.session,
        SceneVersion,
        store.project,
        SceneVersion.erased_at.is_(None) & (SceneVersion.format == "prose"),
    )
    lengths = {
        row.id: row.char_count
        for row in await versions.list(
            limit=None,
            extra=(SceneVersion.id.in_(chosen_ids),) if len(chosen_ids) <= 900 else (),
            options=(
                load_only(SceneVersion.id, SceneVersion.char_count, raiseload=True),
            ),
        )
        if row.id in chosen_ids
    }
    kept: list[Scene] = []
    older_omitted = []
    used = len("EARLIER TEXT\n[]")
    for row in near:
        assert row.chosen_version_id is not None
        characters = lengths.get(row.chosen_version_id, 0)
        if not characters:
            continue
        if used >= LIMITS["wide"].earlier:
            older_omitted.append(row.id)
            continue
        overhead = len(wire({"title": row.title, "text": "", "picked": False}))
        used += overhead + characters + bool(kept)
        kept.append(row)
    selected = {
        row.chosen_version_id
        for row in kept + picked + ([next_scene] if next_scene else [])
        if row.chosen_version_id is not None
    }
    if not selected:
        return [], older_omitted, [], None
    excerpts: dict[UUID, Excerpt] = {}
    scene_for = {row.id: row for row in placed}
    for version in await versions.list(
        limit=None,
        extra=(SceneVersion.id.in_(selected),),
        options=(
            load_only(
                SceneVersion.id,
                SceneVersion.scene_id,
                SceneVersion.content,
                raiseload=True,
            ),
        ),
    ):
        if (
            row := scene_for.get(version.scene_id)
        ) is not None and row.chosen_version_id == version.id:
            text = version.content["text"]
            assert isinstance(text, str)
            excerpts[row.id] = Excerpt(row.id, version.id, row.title, text)
    if any(row.id not in excerpts for row in picked):
        raise invalid_field("body.earlier_scene_ids", "scene_earlier_choice_required")
    return (
        [excerpts[row.id] for row in kept if row.id in excerpts],
        older_omitted,
        [excerpts[row.id] for row in picked],
        excerpts.get(next_scene.id) if next_scene is not None else None,
    )


async def scene_source(
    store: SceneStore, scene_id: UUID, request: ContextRequest
) -> ContextSource:
    scene = await store.live.get(scene_id)
    plan = await store.plan(scene.id)
    writing = Writing.model_validate(store.project.writing, context=STORED_TEXT)
    settings = ProjectSettings.from_storage(store.project.settings)
    rules = await ProjectChildRepository(
        store.session, ProjectRule, store.project, ProjectRule.deleted_at.is_(None)
    ).list(limit=None)

    roots, unplaced = outline_tree(
        await OutlineStore(store.session, store.project).list_nodes()
    )
    tree = [entry for root in [*roots, *unplaced] for entry in walk(root)]
    nearby = outline_neighbours(tree, set(plan.outline_node_ids))
    standard_ids = list(
        dict.fromkeys(
            identifier
            for identifier in (
                plan.brief.pov_id,
                *(member.character_id for member in plan.cast),
                plan.place_id,
                *plan.brief.extra_card_ids,
            )
            if identifier is not None
        )
    )
    wide_ids = list(
        dict.fromkeys(
            [
                *standard_ids,
                *(
                    UUID(identifier)
                    for node in nearby.own
                    for identifier in node.entity_ids
                ),
            ]
        )
    )
    entities = ProjectChildRepository(
        store.session, Entity, store.project, Entity.deleted_at.is_(None)
    )
    available = {
        entity.id: entity
        for entity in await entities.list(
            limit=None, extra=(Entity.id.in_(wide_ids),) if len(wide_ids) <= 900 else ()
        )
        if entity.id in wide_ids
    }
    data = {
        identifier: (
            character_brief(entity, "writer")
            if entity.kind == "character"
            else parse_data(
                cast(EntityKind, entity.kind), entity.data, from_storage=True
            )
        )
        for identifier, entity in available.items()
    }
    referenced = {ref.id for content in data.values() for ref in references(content)}
    names = {entity.id: entity.name for entity in available.values()}
    missing = referenced.difference(names)
    if missing:
        for entity in await entities.list(
            limit=None,
            extra=(Entity.id.in_(missing),) if len(missing) <= 900 else (),
            options=(load_only(Entity.id, Entity.name, raiseload=True),),
        ):
            if entity.id in missing:
                names[entity.id] = entity.name
    cast_notes = {
        member.character_id: member.note for member in plan.cast if member.note
    }
    rendered = [
        RenderedCard(
            identifier,
            available[identifier].revision,
            {
                **writer_card(available[identifier], data[identifier], names),
                **(
                    {"scene_note": cast_notes[identifier]}
                    if identifier in cast_notes
                    else {}
                ),
            },
            pov=identifier == plan.brief.pov_id,
        )
        for identifier in wide_ids
        if identifier in available
    ]
    standard = [entry for entry in rendered if entry.identifier in standard_ids]
    pov = available.get(plan.brief.pov_id) if plan.brief.pov_id else None
    place = available.get(plan.place_id) if plan.place_id else None

    placed = [row for row in await store.list_scenes() if row.narrative_pos is not None]
    position = next(
        (index for index, row in enumerate(placed) if row.id == scene_id), None
    )
    before = placed[:position] if position is not None else []
    next_scene = (
        placed[position + 1]
        if position is not None and position + 1 < len(placed)
        else None
    )
    earlier, older_omitted, picks, next_excerpt = await scene_excerpts(
        store, placed, before, next_scene, request.earlier_scene_ids
    )
    reveals = []
    for row in before:
        line = SceneBrief.model_validate(row.brief, context=STORED_TEXT).reveals
        if line.strip():
            reveals.append((row.id, row.title, line))
    return ContextSource(
        scene,
        writing,
        settings,
        store.project.writing_language,
        plan.brief,
        pov.name if pov else None,
        place.name if place else None,
        rules,
        tree,
        standard,
        rendered,
        nearby,
        earlier,
        older_omitted,
        picks,
        next_excerpt,
        reveals,
    )


async def call_blocks(
    store: SceneStore,
    scene: Scene,
    request: ContextRequest,
    prompt: Prompt,
    target: SceneLength,
    *,
    save_draft_base: bool = False,
) -> tuple[CallBlock, ...]:
    def rendered(
        parts: dict[str, object],
        *,
        approach_item_id: UUID | None = None,
        instruction_hash: str | None = None,
        base_version_id: UUID | None = None,
        title: str | None = None,
        flavour: Flavour | None = None,
        output_characters: int | None = None,
        base_text: str | None = None,
    ) -> CallBlock:
        instruction = prompt.text.replace(
            "<target_length>", str(output_characters or target)
        )
        content = f"{instruction}\n{block('CALL INPUT', parts)}"
        return CallBlock(
            ContextBlock(9, content),
            approach_item_id,
            instruction_hash,
            base_version_id,
            title,
            flavour,
            output_characters or (target if request.tool == "scene_write" else None),
            screenplay=request.format == "screenplay",
            base_text=base_text,
        )

    if request.tool == "scene_approaches":
        return (
            rendered(
                {"AUTHOR NOTE": request.author_note},
                instruction_hash=hash_text(request.author_note)
                if request.author_note
                else None,
            ),
        )
    if request.tool == "scene_write":
        if request.approach_item_ids:
            items = ProjectChildRepository(
                store.session, AssistItem, store.project, true()
            )
            calls = []
            for identifier in request.approach_item_ids:
                item = await items.get(identifier)
                run = await project_runs(
                    store.session, scene.owner_id, scene.project_id
                ).get(item.run_id)
                if (
                    run.anchor != {"scene_id": str(scene.id)}
                    or run.tool != "scene_approaches"
                    or item.kind != "option"
                ):
                    raise invalid_field("body.approach_item_ids", "reference_missing")
                keys = (
                    "title",
                    "flavour",
                    "opens_on",
                    "ends_on",
                    "carried_by",
                    "leaves_out",
                    "risk",
                )
                approach = {key: item.content.get(key) for key in keys}
                if len(wire(approach)) > 1000 or any(
                    value is not None and not isinstance(value, str)
                    for value in approach.values()
                ):
                    raise invalid_field("body.approach_item_ids", "bad_value")
                calls.append(
                    rendered(
                        {"APPROACH": approach, "target_length": target},
                        approach_item_id=item.id,
                        title=str(approach["title"])[:200]
                        if approach["title"]
                        else None,
                        flavour=(
                            "expected"
                            if approach["flavour"] == "expected"
                            else "surprise"
                            if approach["flavour"] == "surprise"
                            else None
                        ),
                    )
                )
            return tuple(calls)
        assert request.direction is not None
        return (
            rendered(
                {"DIRECTION": request.direction, "target_length": target},
                instruction_hash=hash_text(request.direction),
            ),
        )
    versions = SceneVersions(store, request.format)
    base_id = request.base_version_id
    if base_id is not None or save_draft_base:
        if base_id is not None:
            version = await versions.get_version(scene.id, base_id)
        else:
            assert request.draft_revision is not None
            version = await versions.snapshot_draft(
                scene.id, request.draft_revision, "base"
            )
            base_id = version.id
        text = version.content["text"]
        assert isinstance(text, str)
    else:
        assert request.draft_revision is not None
        draft = await versions.get_draft(scene.id)
        check_revision(
            draft.revision if draft is not None else 0, request.draft_revision
        )
        if draft is None:
            raise AppError("not_found", 404)
        text = draft.text
        if not text:
            raise invalid_field("body.text", "scene_empty_draft")
    expected_output = len(text)
    if request.tool == "scene_continue":
        room = PROSE_LIMIT - len(text)
        if room <= 0:
            raise AppError("scenes.continuation_no_room", 409, {"limit": PROSE_LIMIT})
        expected_output = min(target, room)
    label = "BASE TEXT" if request.tool == "scene_revise" else "TEXT SO FAR"
    return (
        rendered(
            {
                label: text,
                "INSTRUCTION": request.instruction,
                "target_length": expected_output
                if request.tool == "scene_continue"
                else target,
            },
            base_version_id=base_id,
            instruction_hash=hash_text(request.instruction)
            if request.instruction
            else None,
            output_characters=expected_output,
            base_text=text if request.format == "screenplay" else None,
        ),
    )


def scene_block(
    source: ContextSource, target: int
) -> tuple[str, list[UUID], list[ContextCut]]:
    own = source.brief.reveals
    project_line = source.writing.revealed_before
    used = len(own) + len(project_line)
    kept = []
    for line in reversed(source.reveals):
        if used + len(line[2]) > 4000:
            break
        used += len(line[2])
        kept.append(line)
    kept.reverse()
    omitted = [
        identifier
        for identifier, _, _ in source.reveals[: len(source.reveals) - len(kept)]
    ]
    lines: list[dict[str, str]] = (
        [{"line": project_line}] if project_line.strip() else []
    )
    lines.extend({"scene": title, "line": text} for _, title, text in kept)
    return (
        block(
            "SCENE",
            {
                "title": source.scene.title,
                "point_of_view": source.pov,
                "place": source.place,
                "target_length": target,
                "ALREADY REVEALED": lines,
                "REVEALED HERE": own,
                "AUTHOR NOTES": source.brief.notes,
            },
        ),
        [identifier for identifier, _, _ in kept],
        (
            [ContextCut(kind="reveal_lines", ids=omitted, omitted=len(omitted))]
            if omitted
            else []
        ),
    )


def style_block(writing: Writing) -> tuple[str, list[int], list[ContextCut]]:
    notes = fit_prefix(writing.style_notes, lambda text: len(wire(text)) <= 2000)
    cuts = (
        [ContextCut(kind="style_notes", shortened=1)]
        if notes != writing.style_notes
        else []
    )
    samples: list[dict[str, str]] = []
    shortened = 0
    for sample in writing.style_samples:

        def fits(text: str, label: str = sample.label) -> bool:
            return len(wire([*samples, {"label": label, "text": text}])) <= 4000

        if not fits(""):
            break
        text = fit_prefix(sample.text, fits)
        samples.append({"label": sample.label, "text": text})
        if text != sample.text:
            shortened = 1
            break
    omitted = len(writing.style_samples) - len(samples)
    if omitted or shortened:
        cuts.append(
            ContextCut(kind="style_samples", omitted=omitted, shortened=shortened)
        )
    return (
        block("STYLE", {"notes": notes, "samples": samples}),
        [len(notes), *(len(sample["text"]) for sample in samples)],
        cuts,
    )


def build_context(
    source: ContextSource,
    size: Size,
    tool: SceneTool,
    target: int,
    system: Prompt,
    prompt: Prompt,
    calls: tuple[CallBlock, ...],
) -> PreparedScene:
    limits = LIMITS[size]
    style, style_lengths, style_cuts = style_block(source.writing)
    scene, reveal_ids, reveal_cuts = scene_block(source, target)
    project = block(
        "PROJECT",
        {
            "theme": source.settings.theme,
            "genres": source.settings.genres,
            "genre_other": source.settings.genre_other,
            "tags": source.settings.tags,
            "writing_language": source.writing_language,
        },
    )
    project += "\n" + block(
        "RULES",
        [{"text": rule.text, "applies_to": rule.applies_to} for rule in source.rules],
    )
    next_payload = None
    next_cut: list[ContextCut] = []
    next_meta = None
    if source.next_excerpt is not None:
        excerpt = source.next_excerpt
        next_text = fit_prefix(
            excerpt.text,
            lambda text: (
                len(block("NEXT TEXT", {"title": excerpt.title, "text": text})) <= 1500
            ),
        )
        if next_text:
            next_payload = {"title": excerpt.title, "text": next_text}
            next_meta = EarlierText(
                version_id=excerpt.version_id, characters=len(next_text)
            )
        if next_text != excerpt.text:
            next_cut = [
                ContextCut(
                    kind="next_text",
                    ids=[excerpt.scene_id],
                    omitted=int(not next_text),
                    shortened=int(bool(next_text)),
                )
            ]
    following = block("NEXT TEXT", next_payload)
    cards = source.cards if size == "standard" else source.wide_cards
    builders: dict[int, Callable[[int], Packed]] = {
        5: lambda cap: earlier_block(
            source.earlier, source.picks, limits.earlier, cap, source.older_omitted
        ),
        3: lambda cap: map_block(source.tree, cap),
        4: lambda cap: cast_block(cards, cap),
        6: lambda cap: surroundings_block(source.nearby, cap),
    }
    caps = {
        3: limits.outline,
        4: limits.cast,
        5: limits.earlier + len(source.picks) * 4000,
        6: limits.surroundings,
    }
    packed = {number: build(caps[number]) for number, build in builders.items()}
    fixed = {0: system.text, 1: project, 2: style, 7: following, 8: scene}
    excess = (
        sum(map(len, fixed.values()))
        + sum(len(result.content) for result in packed.values())
        - limits.total
    )
    for number, build in builders.items():
        if excess <= 0:
            break
        before = len(packed[number].content)
        # Protected entries stay even when their minimum is larger than this target.
        packed[number] = build(min(caps[number], before - excess))
        excess -= before - len(packed[number].content)
    common = tuple(
        ContextBlock(
            number,
            fixed[number] if number in fixed else packed[number].content,
            cache=tool != "scene_approaches" and number in CACHE_MARKS,
        )
        for number in range(9)
    )
    available = len(source.brief.notes) <= SCENE_NOTES_LIMIT and excess <= 0
    cuts = [
        *style_cuts,
        *(cut for number in sorted(packed) for cut in packed[number].cuts),
        *next_cut,
        *reveal_cuts,
    ]
    trace = SceneContextManifest(
        context_size=size,
        scene_revision=source.scene.revision,
        outline_map=packed[3].outline_map,
        node_revisions={node.id: node.effective_revision for node in packed[6].nodes},
        entity_revisions=dict(packed[4].entity_revisions),
        earlier_text=list(packed[5].earlier),
        next_text=next_meta,
        reveal_scene_ids=reveal_ids,
        rule_ids=[rule.id for rule in source.rules],
        style_hash=hash_text(style),
        style_lengths=style_lengths,
        prompt_versions=[system.version, prompt.version],
        cut_details=cuts,
    )
    preview = ContextSizePreview(
        context_size=size,
        context_digest=scene_context_digest(common, calls),
        limit=limits.total,
        available=available,
        common_characters=sum(len(item.content) for item in common),
        common_blocks=[
            ContextBlockSize(
                block=item.number, characters=len(item.content), cache=item.cache
            )
            for item in common
        ],
        per_call_characters=[len(item.block.content) for item in calls],
        cut_details=cuts,
        pov_shortened=packed[4].pov_shortened,
    )
    return PreparedScene(common, calls, preview, trace)


async def prepare_context(
    store: SceneStore,
    scene_id: UUID,
    request: ContextRequest,
    prompts: dict[str, Prompt],
    *,
    save_draft_base: bool = False,
) -> tuple[ContextSource, dict[Size, PreparedScene]]:
    source = await scene_source(store, scene_id, request)
    target = (
        request.target_length
        or source.brief.target_length
        or source.writing.scene_length
    )
    system = prompts["_planner" if request.tool == "scene_approaches" else "_writer"]
    prompt = prompts[request.tool]
    calls = await call_blocks(
        store, source.scene, request, prompt, target, save_draft_base=save_draft_base
    )
    if request.format == "screenplay":
        from app.services.screenplay_runs import prepare_screenplay_calls

        result, _ = await prepare_screenplay_calls(
            store, [scene_id], (prompts["_screenwriter"], prompt), revision=calls[0]
        )
        [item] = result
        trace = item.call.trace
        assert trace is not None
        return source, {
            size: PreparedScene(
                (),
                (item.call,),
                item.preview.model_copy(update={"context_size": size}),
                trace.model_copy(update={"context_size": size}),
            )
            for size in LIMITS
        }
    return source, {
        size: build_context(source, size, request.tool, target, system, prompt, calls)
        for size in LIMITS
    }


def select_context(
    source: ContextSource, request: ContextRequest, prepared: dict[Size, PreparedScene]
) -> PreparedScene:
    selected = request.context_size or source.writing.context_size
    result = prepared[selected]
    if not result.preview.available:
        notes_length = len(source.brief.notes)
        params: dict[str, object] = {
            "selected_size": selected,
            "sizes": [
                item.preview.model_dump(mode="json") for item in prepared.values()
            ],
        }
        if notes_length > SCENE_NOTES_LIMIT:
            raise AppError(
                "scenes.notes_too_long",
                409,
                {**params, "limit": SCENE_NOTES_LIMIT, "characters": notes_length},
            )
        raise AppError(
            "scenes.context_too_large",
            409,
            params,
        )
    return result


async def context_preview(
    store: SceneStore,
    scene_id: UUID,
    request: ContextRequest,
    prompts: dict[str, Prompt],
    ai: AiRouter,
) -> ContextPreview:
    source, prepared = await prepare_context(store, scene_id, request, prompts)
    context = select_context(source, request, prepared)
    spend = await scene_spend(store, scene_id)
    # The approaches estimate uses observed output lengths. Other prompts
    # prepare the expected output length along with the call block.
    target = context.calls[0].output_characters or 0
    if request.tool == "scene_revise":
        cap, rates, pricing_status = await revise_quote(
            ai, store, target, format=request.format
        )
    else:
        cap = OUTPUT_CAPS[request.tool]
        pricing, pricing_status = await scene_pricing(
            ai, store, request.tool, format=request.format
        )
        rates = await rates_for_scene(store, pricing) if pricing is not None else None
    sizes = [
        item.preview.model_copy(
            update={
                "estimate": estimate_cost(
                    item.preview, rates, request.tool, target, cap
                )
            }
        )
        if rates is not None
        else item.preview
        for item in prepared.values()
    ]
    return ContextPreview(
        selected_size=context.preview.context_size,
        sizes=sizes,
        calls=len(context.calls),
        output_cap_tokens=cap,
        known_cost_usd=nusd_to_usd_str(spend.totals.known_nusd),
        unknown_cost_calls=spend.totals.unknown_cost_calls,
        unsettled_calls=spend.totals.unsettled_calls,
        active_runs=spend.active_runs,
        budget_unreliable=pricing_status != "priced"
        or bool(spend.totals.unknown_cost_calls),
        price_unavailable=pricing_status == "missing_price",
        pricing_status=pricing_status,
        budget_every_run=project_budget(source.writing) == 0,
        budget_usd=nusd_to_usd_str(budget_limit(source.scene, source.writing)),
        includes_earlier_reveals=source.scene.narrative_pos is not None,
    )
