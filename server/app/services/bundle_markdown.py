import re
from collections import defaultdict
from collections.abc import Iterator
from typing import Any
from uuid import UUID

from app.core.i18n import translate
from app.services.bundle_data import BundleNode
from app.services.bundle_export import Export
from app.services.entities import references
from app.services.entity_data import CharacterData
from app.services.scene_assembly import Assembly, AssemblyScene

INLINE_MARKDOWN = re.compile(r"([\x60*_\[<])")
BLOCK_MARKER = re.compile(r"^([ \t]*)([#\-+>])")
ORDERED_MARKER = re.compile(r"^([ \t]*[0-9]+)([.)])(?=[ \t]|$)")


def escape_line(value: str) -> str:
    value = INLINE_MARKDOWN.sub(r"\\\1", value)
    value = BLOCK_MARKER.sub(r"\1\\\2", value)
    return ORDERED_MARKER.sub(r"\1\\\2", value)


def one_line(value: str) -> str:
    return " ".join(value.splitlines())


def inline(value: str) -> str:
    return escape_line(one_line(value))


def bullet(prefix: str, value: str, suffix: str = "") -> Iterator[str]:
    # Normalize leading indentation so a paragraph cannot become a code block.
    lines = [escape_line(line.lstrip(" \t")) for line in value.splitlines()] or [""]
    lines[-1] += suffix
    yield f"- {prefix}{lines[0]}"
    yield from indent(iter(lines[1:]))


def indent(lines: Iterator[str]) -> Iterator[str]:
    for line in lines:
        yield "  " + line if line else ""


def markdown(export: Export, messages: dict[str, dict[str, str]], locale: str) -> str:
    def label(key: str) -> str:
        return translate(messages, f"export.{key}", locale, {})

    def labelled(key: str, value: str) -> str:
        return f"**{label(key)}** · {value}"

    def lines(key: str, value: Any) -> Iterator[str]:
        if value is None or value == [] or value == {} or value == "":
            return
        if isinstance(value, dict):
            if key == "extra_fields":
                for name, item in value.items():
                    yield from bullet(f"**{inline(name)}** · ", item)
            else:
                if key in {"persona", "true_self"} and all(
                    v is None for v in value.values()
                ):
                    return
                yield f"- **{label(key)}**"
                for field, text in value.items():
                    yield from indent(lines(field, text))
        elif isinstance(value, list):
            yield f"- **{label(key)}**"
            for item in value:
                if isinstance(item, dict):
                    fields = [
                        f"{label(k)} · {one_line(v) if k == 'title' else v}"
                        for k, v in item.items()
                        if v is not None
                    ]
                    yield from indent(bullet("", " · ".join(fields)))
                else:
                    yield f"  - {inline(item)}"
        elif isinstance(value, bool):
            if value:
                yield f"- **{label(key)}**"
        else:
            yield from bullet(labelled(key, ""), str(value))

    def name(target: UUID) -> str:
        value = export.entity_names.get(target)
        return inline(value) if value is not None else label("missing")

    bundle = export.bundle
    output = [
        f"# {inline(bundle.project.name)}",
        "",
        labelled("writing_language", inline(bundle.project.writing_language)),
        "",
    ]
    if settings := bundle.settings:
        if settings.theme:
            output.extend(bullet(labelled("theme", ""), settings.theme))
            output.append("")
        if settings.genres:
            genres = [
                settings.genre_other
                if genre == "other" and settings.genre_other
                else genre
                for genre in settings.genres
            ]
            output.extend(
                [labelled("genres", ", ".join(inline(genre) for genre in genres)), ""]
            )
        if settings.tags:
            output.extend([labelled("tags", ", ".join(map(inline, settings.tags))), ""])
    if bundle.rules:
        output.extend([f"## {label('rules')}", ""])
        for rule in bundle.rules:
            applies = f" ({label(rule.applies_to)})" if rule.applies_to else ""
            output.extend(bullet("", rule.text, applies))
        output.append("")

    children: dict[UUID | None, list[BundleNode]] = defaultdict(list)
    unplaced = []
    for node in bundle.outline_nodes:
        if node.position is None:
            unplaced.append(node)
        else:
            children[node.parent_id].append(node)

    def render_node(node: BundleNode, heading: int) -> None:
        output.extend([f"{'#' * heading} {inline(node.title)}", ""])
        markers = [label(node.state)]
        if node.pinned:
            markers.append(label("pinned"))
        output.extend([" · ".join(markers), ""])
        if node.purpose:
            output.extend(bullet(labelled("purpose", ""), node.purpose))
        if node.body:
            output.extend(bullet(labelled("body", ""), node.body))
        if node.purpose or node.body:
            output.append("")
        if node.entity_ids:
            output.extend(
                [labelled("cards", ", ".join(map(name, node.entity_ids))), ""]
            )
        for child in children[node.id]:
            render_node(child, min(6, heading + 1))

    if children[None]:
        output.extend([f"## {label('outline')}", ""])
        for root in children[None]:
            render_node(root, 3)
    if unplaced:
        output.extend([f"## {label('unplaced')}", ""])
        for node in unplaced:
            render_node(node, 3)

    for kind in ("character", "place", "faction", "item", "lore"):
        cards = [entity for entity in bundle.entities if entity.kind == kind]
        if not cards:
            continue
        output.extend([f"## {label(kind)}", ""])
        for entity in cards:
            output.extend([f"### {inline(entity.name)}", ""])
            fields = entity.model_dump(
                include={"summary", "aliases", "provenance", "sources", "secret"}
            )
            data = entity.validated_data(from_storage=True)
            fields.update(
                data.model_dump(
                    exclude={
                        "schema_version",
                        "relations",
                        "parent_place_id",
                        "initial_holder_id",
                    }
                )
            )
            for key, value in fields.items():
                if key == "provenance" and value is not None:
                    value = label(value)
                output.extend(lines(key, value))
            for ref in references(data):
                if isinstance(data, CharacterData):
                    relation_index = int(ref.field.split(".")[1])
                    relation = data.relations[relation_index]
                    relation_name = labelled("relations", name(ref.id))
                    output.extend(bullet(f"{relation_name} · ", relation.label))
                else:
                    output.append(f"- {labelled(ref.field, name(ref.id))}")
            output.append("")

    if bundle.ideas:
        output.extend([f"## {label('ideas')}", ""])
        for idea in bundle.ideas:
            tags = (
                " · " + labelled("tags", ", ".join(map(inline, idea.tags)))
                if idea.tags
                else ""
            )
            output.extend(bullet(f"[{label(idea.status)}] ", idea.text, tags))
        output.append("")
    return "\n".join(output).rstrip() + "\n"


def scene_markdown(
    assembly: Assembly, messages: dict[str, dict[str, str]], locale: str
) -> str:
    def label(key: str) -> str:
        return translate(messages, f"export.{key}", locale, {})

    lines: list[str] = []
    unfinished = set(assembly.report.unfinished)

    def render(scene: AssemblyScene, level: str) -> None:
        lines.extend([f"{level} {inline(scene.title)}", ""])
        if scene.id in unfinished:
            lines.extend([f"*{label('scene_unfinished')}*", ""])
        if scene.text is None:
            lines.extend([f"*{label('scene_not_chosen')}*", ""])
        else:
            lines.extend([scene.text, ""])

    if assembly.scenes:
        lines.extend([f"## {label('scenes')}", ""])
        for scene in assembly.scenes:
            if scene.placed:
                render(scene, "###")
        unplaced = [scene for scene in assembly.scenes if not scene.placed]
        if unplaced:
            lines.extend([f"### {label('scene_unplaced')}", ""])
            for scene in unplaced:
                render(scene, "####")
    issues = (
        ("scene_not_chosen", assembly.report.not_chosen),
        ("scene_unplaced", assembly.report.unplaced),
        ("scene_draft_differs", assembly.report.draft_differs),
        ("scene_unfinished", assembly.report.unfinished),
    )
    if any(identifiers for _, identifiers in issues):
        lines.extend([f"## {label('scene_report')}", ""])
        for key, identifiers in issues:
            for identifier in identifiers:
                lines.append(
                    f"- **{inline(assembly.titles[identifier])}** · {label(key)}"
                )
        lines.append("")
    return "\n".join(lines)
