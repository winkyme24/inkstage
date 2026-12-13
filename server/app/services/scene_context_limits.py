import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.db.models import OutlineNode
from app.services.scene_data import (
    ContextCut,
    EarlierText,
    SceneOutlineMap,
    Size,
    hash_text,
)

PARAGRAPH = re.compile(r"(?:\r\n|[\r\n])(?:[ \t]*(?:\r\n|[\r\n]))*")


@dataclass(frozen=True)
class Limits:
    outline: int
    cast: int
    earlier: int
    surroundings: int
    total: int


LIMITS: dict[Size, Limits] = {
    "standard": Limits(8000, 8000, 8000, 10000, 45000),
    "wide": Limits(20000, 24000, 30000, 30000, 120000),
}


def wire(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def block(label: str, value: object) -> str:
    return f"{label}\n{wire(value)}"


def fit_prefix(text: str, fits: Callable[[str], bool]) -> str:
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(text[:middle]):
            low = middle
        else:
            high = middle - 1
    return text[:low]


@dataclass(frozen=True)
class Packed:
    content: str = field(repr=False)
    cuts: tuple[ContextCut, ...] = ()
    nodes: tuple[OutlineNode, ...] = field(default=(), repr=False)
    entity_revisions: tuple[tuple[UUID, int], ...] = ()
    earlier: tuple[EarlierText, ...] = ()
    fits: bool = True
    outline_map: SceneOutlineMap | None = None


def map_block(tree: list[tuple[OutlineNode, int]], limit: int) -> Packed:
    entries = [
        (
            depth,
            wire(
                {
                    "depth": depth,
                    "title": node.title,
                    "state": node.state,
                    "pinned": node.pinned,
                }
            ),
        )
        for node, depth in tree
    ]

    def content(kept: int) -> str:
        titles = ",".join(text for depth, text in entries if depth <= kept)
        omitted = sum(depth > kept for depth, _ in entries)
        return f'OUTLINE\n{{"nodes":[{titles}],"omitted":{omitted}}}'

    depth = max((depth for depth, _ in entries), default=-1)
    rendered = content(depth)
    while depth >= 0 and len(rendered) > limit:
        depth -= 1
        rendered = content(depth)
    omitted = sum(level > depth for _, level in tree)
    cuts = (ContextCut(kind="outline", omitted=omitted),) if omitted else ()
    return Packed(
        rendered,
        cuts,
        fits=len(rendered) <= limit,
        outline_map=SceneOutlineMap(
            hash=hash_text(rendered),
            depth=depth if depth >= 0 else None,
            count=len(tree) - omitted,
        ),
    )


@dataclass(frozen=True)
class RenderedCard:
    identifier: UUID
    revision: int
    data: dict[str, object] = field(repr=False)


def cast_block(cards: list[RenderedCard], limit: int) -> Packed:
    entries: list[str] = []
    used = len("CAST\n[]")
    for card in cards[:20]:
        line = wire(card.data)
        size = len(line) + bool(entries)
        if used + size > limit:
            break
        entries.append(line)
        used += size
    omitted = [card.identifier for card in cards[len(entries) :]]
    cuts = (
        (ContextCut(kind="cast", ids=omitted, omitted=len(omitted)),) if omitted else ()
    )
    kept = tuple((card.identifier, card.revision) for card in cards[: len(entries)])
    return Packed(
        f"CAST\n[{','.join(entries)}]", cuts, entity_revisions=kept, fits=used <= limit
    )


@dataclass(frozen=True)
class Excerpt:
    scene_id: UUID
    version_id: UUID
    title: str
    text: str = field(repr=False)

    def entry(self, text: str, *, picked: bool) -> str:
        return wire({"title": self.title, "text": text, "picked": picked})


def paragraph_tail(entry: Excerpt, cap: int, *, picked: bool) -> str | None:
    if len(entry.entry(entry.text, picked=picked)) <= cap:
        return entry.text
    # Keep a complete suffix or omit the excerpt when no paragraph fits.
    offsets = [
        part.end()
        for part in PARAGRAPH.finditer(entry.text)
        if part.end() < len(entry.text)
    ]
    low, high = 0, len(offsets)
    while low < high:
        middle = (low + high) // 2
        if len(entry.entry(entry.text[offsets[middle] :], picked=picked)) <= cap:
            high = middle
        else:
            low = middle + 1
    return entry.text[offsets[low] :] if low < len(offsets) else None


def earlier_block(
    earlier: list[Excerpt],
    picks: list[Excerpt],
    near_limit: int,
    total_limit: int,
    older_omitted: list[UUID],
) -> Packed:
    entries: list[str] = []
    lengths: list[EarlierText] = []
    cuts: list[ContextCut] = []
    used = len("EARLIER TEXT\n[]")
    for picked, group in ((False, earlier), (True, picks)):
        omitted: list[UUID] = []
        shortened: list[UUID] = []
        boundary = False
        for entry in group:
            if boundary:
                omitted.append(entry.scene_id)
                continue
            available = total_limit - used - bool(entries)
            cap = min(available, 4000 if picked else near_limit - used - bool(entries))
            tail = paragraph_tail(entry, cap, picked=picked)
            if tail is None:
                omitted.append(entry.scene_id)
                boundary = not picked
                continue
            line = entry.entry(tail, picked=picked)
            used += len(line) + bool(entries)
            entries.append(line)
            lengths.append(
                EarlierText(version_id=entry.version_id, characters=len(tail))
            )
            if tail != entry.text:
                shortened.append(entry.scene_id)
                boundary = not picked
        if not picked:
            omitted.extend(older_omitted)
        if omitted or shortened:
            cuts.append(
                ContextCut(
                    kind="picked_text" if picked else "earlier_text",
                    ids=[*shortened, *omitted],
                    omitted=len(omitted),
                    shortened=len(shortened),
                )
            )
    return Packed(
        f"EARLIER TEXT\n[{','.join(entries)}]",
        tuple(cuts),
        earlier=tuple(lengths),
        fits=used <= total_limit,
    )


@dataclass(frozen=True)
class Neighbours:
    own: tuple[OutlineNode, ...]
    children: tuple[OutlineNode, ...]
    upstream: tuple[OutlineNode, ...]
    pinned: tuple[OutlineNode, ...]
    fixed: tuple[OutlineNode, ...]
    ancestors: tuple[OutlineNode, ...]


def node_entry(node: OutlineNode, group: str, *, short: bool = False) -> str:
    data = {"group": group, "title": node.title, "purpose": node.purpose}
    if not short:
        return wire(
            {**data, "body": node.body, "state": node.state, "pinned": node.pinned}
        )
    return wire(data)


def surroundings_block(nearby: Neighbours, limit: int) -> Packed:
    entries = {
        group: [node_entry(node, group) for node in getattr(nearby, group)]
        for group in ("own", "children", "upstream", "pinned", "fixed", "ancestors")
    }
    omitted: list[UUID] = []
    shortened: list[UUID] = []
    number = sum(len(items) for items in entries.values())
    used = (
        len("SURROUNDINGS\n[]")
        + max(number - 1, 0)
        + sum(len(text) for items in entries.values() for text in items)
    )
    for group in ("ancestors", "fixed", "upstream", "children", "pinned"):
        items = entries[group]
        nodes = getattr(nearby, group)
        for index in range(len(items) - 1, -1, -1):
            if used <= limit:
                break
            node = nodes[index]
            old = items[index]
            if group == "ancestors":
                if node.body is None:
                    continue
                items[index] = wire(
                    {
                        "group": group,
                        "title": node.title,
                        "purpose": node.purpose,
                        "state": node.state,
                        "pinned": node.pinned,
                    }
                )
                shortened.append(node.id)
                used += len(items[index]) - len(old)
            elif group == "pinned":
                items[index] = node_entry(node, group, short=True)
                shortened.append(node.id)
                used += len(items[index]) - len(old)
            else:
                items[index] = ""
                omitted.append(node.id)
                used -= len(old) + (number > 1)
                number -= 1
    body = ",".join(text for items in entries.values() for text in items if text)
    nodes = tuple(
        node
        for group, items in entries.items()
        for node, text in zip(getattr(nearby, group), items, strict=True)
        if text
    )
    cuts = (
        (
            ContextCut(
                kind="surroundings",
                ids=[*shortened, *omitted],
                shortened=len(shortened),
                omitted=len(omitted),
            ),
        )
        if shortened or omitted
        else ()
    )
    return Packed(f"SURROUNDINGS\n[{body}]", cuts, nodes, fits=used <= limit)
