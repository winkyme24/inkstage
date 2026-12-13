import json
import re
from collections import Counter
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
    pov_shortened: bool = False


def map_block(tree: list[tuple[OutlineNode, int]], limit: int) -> Packed:
    entries = [
        (
            node,
            depth,
            wire([depth, node.title, node.state, node.pinned, node.position is None]),
        )
        for node, depth in tree
    ]

    head = 'OUTLINE\n{"fields":["depth","title","state","pinned","unplaced"],"nodes":['

    def tail(count: int, states: Counter[str] | None = None) -> str:
        omitted = len(entries) - count
        by_state = "" if states is None else f',"omitted_by_state":{wire(dict(states))}'
        return f'],"omitted":{omitted}{by_state}}}'

    depth = max((depth for _, depth, _ in entries), default=-1)
    retained = [text for _, _, text in entries]
    rendered = head + ",".join(retained) + tail(len(retained))
    while depth > 0 and len(rendered) > limit:
        depth -= 1
        retained = [text for _, level, text in entries if level <= depth]
        rendered = head + ",".join(retained) + tail(len(retained))
    if retained and len(rendered) > limit:
        # Select by priority, then emit the survivors in original outline order.
        states = Counter(node.state for node, _, _ in entries)
        priorities = {"fixed": 0, "rough": 1, "open": 2}
        candidates = sorted(
            (i for i, (_, level, _) in enumerate(entries) if level == depth),
            key=lambda i: (
                -1 if entries[i][0].pinned else priorities.get(entries[i][0].state, 3)
            ),
        )
        chosen: set[int] = set()
        used = len(head)
        for index in candidates:
            node, _, text = entries[index]
            states[node.state] -= 1
            extra = len(text) + bool(chosen)
            if used + extra + len(tail(len(chosen) + 1, states)) > limit:
                states[node.state] += 1
                break
            used += extra
            chosen.add(index)
        retained = [text for i, (_, _, text) in enumerate(entries) if i in chosen]
        rendered = head + ",".join(retained) + tail(len(retained), states)
    omitted = len(entries) - len(retained)
    cuts = (ContextCut(kind="outline", omitted=omitted),) if omitted else ()
    return Packed(
        rendered,
        cuts,
        fits=len(rendered) <= limit,
        outline_map=SceneOutlineMap(
            hash=hash_text(rendered),
            depth=depth if retained else None,
            count=len(retained),
        ),
    )


@dataclass(frozen=True)
class RenderedCard:
    identifier: UUID
    revision: int
    data: dict[str, object] = field(repr=False)
    pov: bool = False


def shorten_pov(data: dict[str, object], limit: int) -> str:
    identity = {key: data[key] for key in ("name", "kind", "secret") if key in data}

    def trim(value: object, length: int) -> object:
        if isinstance(value, str):
            return value[:length]
        if isinstance(value, dict):
            return {
                key: clipped
                for key, item in value.items()
                if (clipped := trim(item, length)) not in (None, "", [], {})
            }
        if isinstance(value, list):
            return [
                clipped
                for item in value
                if (clipped := trim(item, length)) not in (None, "", [], {})
            ]
        return value

    material = {key: value for key, value in data.items() if key not in identity}

    def render(length: int) -> str:
        clipped = trim(material, length)
        assert isinstance(clipped, dict)
        return wire({**identity, **clipped})

    low, high = 0, len(wire(data))
    while low < high:
        middle = (low + high + 1) // 2
        if len(render(middle)) <= limit:
            low = middle
        else:
            high = middle - 1
    return render(low)


def cast_block(cards: list[RenderedCard], limit: int) -> Packed:
    entries: list[str] = []
    kept: list[tuple[UUID, int]] = []
    omitted: list[UUID] = []
    shortened: list[UUID] = []
    used = len("CAST\n[]")
    for card in cards:
        line = wire(card.data)
        if card.pov and len(line) > limit // 2:
            line = shorten_pov(card.data, limit // 2)
            shortened.append(card.identifier)
        size = len(line) + bool(entries)
        if not card.pov and (len(entries) >= 20 or used + size > limit):
            omitted.append(card.identifier)
            continue
        entries.append(line)
        kept.append((card.identifier, card.revision))
        used += size
    cuts = (
        (
            ContextCut(
                kind="cast",
                ids=[*shortened, *omitted],
                omitted=len(omitted),
                shortened=len(shortened),
            ),
        )
        if omitted or shortened
        else ()
    )
    return Packed(
        f"CAST\n[{','.join(entries)}]",
        cuts,
        entity_revisions=tuple(kept),
        fits=used <= limit,
        pov_shortened=bool(shortened),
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
    between: tuple[OutlineNode, ...] = ()


GROUP_LABELS = {
    "own": "this_scene",
    "children": "this_scene_child",
    "upstream": "upstream",
    "between": "between",
    "pinned": "downstream_pinned",
    "fixed": "downstream_fixed",
    "ancestors": "ancestor",
}


def node_entry(
    node: OutlineNode, group: str, *, body: bool = True, short: bool = False
) -> str:
    data: dict[str, object] = {
        "group": GROUP_LABELS[group],
        "title": node.title,
        "purpose": node.purpose,
    }
    if not short:
        data = {**data, "state": node.state, "pinned": node.pinned}
        if body:
            data["body"] = node.body
    elif group == "between":
        data = {**data, "pinned": True}
    return wire(data)


def surroundings_block(nearby: Neighbours, limit: int) -> Packed:
    entries = {
        group: [node_entry(node, group) for node in getattr(nearby, group)]
        for group in GROUP_LABELS
    }
    omitted: list[UUID] = []
    shortened: list[UUID] = []
    number = sum(len(items) for items in entries.values())
    used = (
        len("SURROUNDINGS\n[]")
        + max(number - 1, 0)
        + sum(len(text) for items in entries.values() for text in items)
    )
    for stage in (
        "ancestors",
        "fixed",
        "upstream",
        "between",
        "children",
        "pinned",
        "pinned_between",
    ):
        group = "between" if stage == "pinned_between" else stage
        items = entries[group]
        nodes = getattr(nearby, group)
        for index in range(len(items) - 1, -1, -1):
            if used <= limit:
                break
            node = nodes[index]
            if group == "between" and node.pinned != (stage == "pinned_between"):
                continue
            old = items[index]
            if group == "ancestors":
                if node.body is None:
                    continue
                items[index] = node_entry(node, group, body=False)
                shortened.append(node.id)
                used += len(items[index]) - len(old)
            elif stage in ("pinned", "pinned_between"):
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
