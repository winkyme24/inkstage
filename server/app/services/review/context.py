import json
from dataclasses import dataclass, field
from uuid import UUID

from app.ai.types import Message, TextBlock, TextRequest
from app.core.errors import AppError
from app.db.models import ReviewRun, Scene, SceneVersion
from app.services.assist.tools import read_prompt
from app.services.scene_context import read_scene_context
from app.services.scene_context_data import (
    ClosingBlock,
    ContextReference,
    ContextSizePreview,
    SceneContextRead,
    StandardBlock,
)
from app.services.scene_context_limits import block
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore, check_revision

from .limits import MAX_TOKENS, TEXT_LIMIT, TEXT_WARNING, lengths
from .output import ReviewMaterial, output_schema
from .quotes import paragraphs

BLOCKS = (
    StandardBlock.PROJECT_RULES,
    StandardBlock.SCENE,
    StandardBlock.CAST,
    StandardBlock.SURROUNDINGS,
    StandardBlock.EARLIER_TEXT,
    StandardBlock.NEXT_TEXT,
)


PROMPTS = {
    name: read_prompt(f"{name}.md") for name in ("_review_frame", "review_logic")
}


def prompt(name: str) -> tuple[int, str]:
    version, content = PROMPTS[name]
    return int(version), content


def prompt_versions() -> dict[str, int]:
    return {name: prompt(name)[0] for name in PROMPTS}


def strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for child in value for item in strings(child)]
    if isinstance(value, dict):
        return [
            item
            for key, child in value.items()
            if key != "label"
            for item in strings(child)
        ]
    return []


def labeled_excerpts(value: object, excerpts: dict[str, list[str]]) -> None:
    if isinstance(value, list):
        for entry in value:
            labeled_excerpts(entry, excerpts)
    elif isinstance(value, dict):
        label = value.get("label")
        if isinstance(label, str):
            excerpts[label] = strings(value)
        else:
            for entry in value.values():
                labeled_excerpts(entry, excerpts)


@dataclass(frozen=True)
class Prepared:
    request: TextRequest = field(repr=False)
    material: ReviewMaterial = field(repr=False)
    manifest: dict[str, object]
    preview: ContextSizePreview


def version_text(version: SceneVersion) -> str:
    value = version.content["text"]
    assert isinstance(value, str)
    return value


async def prepare(
    store: SceneStore,
    scene_id: UUID,
    text: str,
    version: SceneVersion | None,
) -> Prepared:
    if len(text) > TEXT_LIMIT:
        raise AppError("review.text_too_long", 422, {"limit": TEXT_LIMIT})
    lines = paragraphs(text)
    frame = prompt("_review_frame")[1]
    instruction = prompt("review_logic")[1]
    reviewed = block(
        "TEXT UNDER REVIEW",
        {
            "label": "T",
            "paragraphs": [
                {"n": paragraph.n, "text": paragraph.text} for paragraph in lines
            ],
        },
    )
    context = await read_scene_context(
        store.session,
        store.project.owner_id,
        store.project.id,
        scene_id,
        SceneContextRead(
            system=frame,
            blocks=BLOCKS,
            closing=(ClosingBlock(reviewed, False), ClosingBlock(instruction, False)),
            cache_prefix_blocks=len(BLOCKS) + 1,
            reference_labels=True,
        ),
    )
    refs = dict(context.manifest.references)
    excerpts: dict[str, list[str]] = {}
    for item in context.blocks[1:-2]:
        # The core emits a label line and compact JSON on the next line.
        for payload in item.content.split("\n")[1::2]:
            labeled_excerpts(json.loads(payload), excerpts)
    if version is not None:
        refs["T"] = ContextReference(
            kind="version", id=version.id, revision=version.version_number
        )
    limits = lengths(store.project.writing_language)
    material = ReviewMaterial(text, lines, limits, refs, excerpts)
    request = TextRequest(
        system=TextBlock(
            content=context.blocks[0].content, cache=context.blocks[0].cache
        ),
        messages=[
            Message(role="user", content=item.content, cache=item.cache)
            for item in context.blocks[1:]
        ],
        max_tokens=MAX_TOKENS,
        needs_output_tokens=MAX_TOKENS,
        json_schema=output_schema(),
    )
    manifest = {
        **context.manifest.model_dump(mode="json"),
        "references": {
            label: ref.model_dump(mode="json") for label, ref in refs.items()
        },
        "block_sizes": [
            {"block": item.number, "characters": len(item.content), "cache": item.cache}
            for item in context.blocks
        ],
        "text_characters": len(text),
        "long_text_warning": len(text) > TEXT_WARNING,
    }
    return Prepared(request, material, manifest, context.preview)


async def source(
    store: SceneStore,
    scene_id: UUID,
    version_id: UUID | None,
    draft_revision: int | None,
) -> Prepared:
    versions = SceneVersions(store)
    if version_id is not None:
        version = await versions.get_version(scene_id, version_id)
        return await prepare(store, scene_id, version_text(version), version)
    assert draft_revision is not None
    draft = await versions.get_draft(scene_id)
    check_revision(draft.revision if draft is not None else 0, draft_revision)
    if draft is None:
        raise AppError("not_found", 404)
    return await prepare(store, scene_id, draft.text, None)


async def check_source(store: SceneStore, run: ReviewRun) -> None:
    await SceneVersions(store).get_version(run.scene_id, run.version_id)


async def review_source(
    store: SceneStore, run: ReviewRun
) -> tuple[Scene, SceneVersion]:
    scene = await store.all.get(run.scene_id)
    version = await SceneVersions(store).generation_base(run.scene_id, run.version_id)
    return scene, version


@dataclass(frozen=True)
class TextState:
    chosen: bool
    working: bool
    erased: bool


async def current_text(
    store: SceneStore,
    run: ReviewRun,
) -> TextState:
    scene, version = await review_source(store, run)
    erased = run.erased_at is not None or version.erased_at is not None
    if scene.deleted_at is not None or version.erased_at is not None:
        return TextState(chosen=False, working=False, erased=erased)
    draft = await SceneVersions(store).get_draft(run.scene_id)
    return TextState(
        chosen=scene.chosen_version_id == run.version_id,
        working=draft is not None and draft.text_hash == version.text_hash,
        erased=erased,
    )
