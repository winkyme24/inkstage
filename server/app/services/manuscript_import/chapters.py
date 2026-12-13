import re
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from typing import Literal

from app.core.errors import AppError
from app.services.entity_data import invalid_field
from app.services.manuscript_import.data import (
    MAX_ENTRIES,
    MAX_VERSION,
    Block,
    Chapter,
    Decoded,
    EntryChoice,
    EntryPreview,
    Figures,
    Finding,
    ImportChoices,
    ImportReport,
    ManuscriptEntryKind,
    SourcePlace,
    characters,
)

NUM = "0-9０-９一二三四五六七八九十百千万零〇两壹贰叁肆伍陆柒捌玖拾佰仟"
VOLUME = re.compile(rf"^(?:第[{NUM}]+[卷部]|卷[{NUM}]+)")
CHAPTER = re.compile(
    rf"^(?:第[{NUM}]+[章回]|Chapter\s+[0-9]+|楔子|引子|序章|序言|序|尾声|后记|番外)",
    re.IGNORECASE,
)
SECTION = re.compile(rf"^(?:第[{NUM}]+节|[（(][{NUM}]+[）)]|[{NUM}]+、|[0-9]+\.)")
DELIMITERS = "：:、.．·-—"
SENTENCE_END = "。．.，,！？!?｡"
MARKDOWN = re.compile(r"^\s{0,3}(#{1,6})[ \t]+(.+)$")

type Heading = Literal["volume", "chapter", "section"]


@dataclass
class Entry:
    kind: ManuscriptEntryKind
    heading: Block | None = None
    volume: Block | None = None
    body: list[Block] = field(default_factory=list)

    def blocks(self) -> list[Block]:
        return [
            block
            for block in (self.volume, self.heading, *self.body)
            if block is not None
        ]


def heading_text(text: str, markdown: bool) -> tuple[str, int | None]:
    if markdown and (match := MARKDOWN.match(text)):
        return match[2].strip(), len(match[1]) - 1
    return text.strip(), None


def _literal_heading(text: str, *, styled: bool = False) -> tuple[Heading | None, bool]:
    patterns: tuple[tuple[re.Pattern[str], Heading], ...] = (
        (VOLUME, "volume"),
        (CHAPTER, "chapter"),
        (SECTION, "section"),
    )
    for pattern, kind in patterns:
        match = pattern.match(text)
        if not match:
            continue
        rest = text[match.end() :]
        separated = not rest or rest[0].isspace() or rest[0] in DELIMITERS
        if styled or (
            len(text) <= 40
            and "\n" not in text
            and (
                separated
                or (kind == "section" and match[0].endswith(("、", ".", "）", ")")))
            )
            and (
                not text.endswith(tuple(SENTENCE_END))
                or (kind == "section" and not rest)
            )
        ):
            return kind, False
        return None, True
    return None, False


def _heading_kinds(
    decoded: Decoded, choices: ImportChoices
) -> tuple[dict[int, Heading], list[int]]:
    if choices.one_chapter:
        return {}, []
    headings: dict[int, Heading] = {}
    levels: dict[int, int] = {}
    styled_chapters: list[int] = []
    explicit_markers: set[int] = set()
    markdown = decoded.kind == "markdown"
    for index, block in enumerate(decoded.blocks):
        if block.contents or not block.structural:
            continue
        title, markdown_level = heading_text(block.text, markdown)
        depth = block.style_level if block.style_level is not None else markdown_level
        kind, doubtful = _literal_heading(title, styled=depth is not None)
        if choices.marker is not None and title == choices.marker:
            if kind not in {"chapter", "volume"} and depth is None:
                explicit_markers.add(index)
            headings[index] = "chapter"
            continue
        if doubtful:
            block.findings.append(
                Finding(kind="doubtful_heading", place=block.place, text=title[:240])
            )
        if kind is not None:
            headings[index] = kind
            if kind == "chapter" and depth is not None:
                styled_chapters.append(depth)
        elif depth is not None:
            levels[index] = depth

    # A standalone Markdown H1 immediately before the chapter list is a title.
    if markdown and levels:
        first = next(iter(levels))
        next_line = next(
            (
                index
                for index in range(first + 1, len(decoded.blocks))
                if decoded.blocks[index].text.strip()
            ),
            None,
        )
        if (
            levels[first] == 0
            and next_line is not None
            and (next_line in headings or levels.get(next_line, 0) > 0)
        ):
            del levels[first]
            _normalize_heading(decoded.blocks[first], markdown=True)
    if levels:
        minimum = (
            min(*styled_chapters, *levels.values())
            if styled_chapters
            else min(levels.values())
        )
        headings.update(
            {
                index: "chapter" if depth == minimum else "section"
                for index, depth in levels.items()
            }
        )

    heading_names = {
        index: heading_text(decoded.blocks[index].text, markdown)[0].casefold()
        for index in headings
    }
    last = {heading_names[index]: index for index in sorted(heading_names)}
    run: list[int] = []
    for index, block in enumerate(decoded.blocks):
        if (
            headings.get(index) in {"volume", "chapter"}
            and index not in explicit_markers
        ):
            run.append(index)
        elif block.structural and block.text.strip():
            _contents(decoded, headings, run, heading_names, last)
            run = []
    _contents(decoded, headings, run, heading_names, last, followed_by_text=False)

    sections = [index for index, kind in headings.items() if kind == "section"]
    if choices.sections_as_chapters or "chapter" not in headings.values():
        headings.update({index: "chapter" for index in sections})
        return headings, []
    return {
        index: kind for index, kind in headings.items() if kind != "section"
    }, sections


def _contents(
    decoded: Decoded,
    headings: dict[int, Heading],
    run: list[int],
    names: dict[int, str],
    last: dict[str, int],
    *,
    followed_by_text: bool = True,
) -> None:
    if len(run) < 2:
        return
    repeated = [
        offset for offset, index in enumerate(run) if last[names[index]] > run[-1]
    ]
    seen: set[str] = set()
    for index in run:
        name = names[index]
        if name in seen:
            break
        seen.add(name)
    offset = len(seen)
    if offset < len(run):
        contents = run[:offset]
    elif repeated:
        contents = run[: repeated[-1] + 1]
    elif followed_by_text and sum(headings[index] == "chapter" for index in run) >= 2:
        final_chapter = next(
            offset
            for offset in range(len(run) - 1, -1, -1)
            if headings[run[offset]] == "chapter"
        )
        # Keep the last volume heading when it introduces the real chapter.
        if final_chapter and headings[run[final_chapter - 1]] == "volume":
            final_chapter -= 1
        contents = run[:final_chapter]
    else:
        return
    for index in contents:
        block = decoded.blocks[index]
        block.findings.append(Finding(kind="contents", place=block.place))
        del headings[index]


def _normalize_heading(block: Block, markdown: bool) -> None:
    if markdown and (match := MARKDOWN.match(block.text)):
        prefix = block.text[match.start(1) : match.start(2)]
        block.text = block.text[: match.start(1)] + match[2]
        block.findings.append(
            Finding(
                kind="markdown_marker",
                place=block.place,
                text=prefix,
                characters=len(prefix),
            )
        )
    if "\n" in block.text:
        line = block.text.strip("\n")
        block.added += line.count("\n")
        block.text = line.replace("\n", " ")
        block.findings.append(Finding(kind="heading_break", place=block.place))


def _entries(decoded: Decoded, choices: ImportChoices) -> tuple[list[Entry], list[int]]:
    headings, sections = _heading_kinds(decoded, choices)
    if not headings:
        return [Entry("chapter", body=decoded.blocks)], sections
    entries: list[Entry] = []
    current = Entry("front")
    for index, block in enumerate(decoded.blocks):
        kind = headings.get(index)
        if kind is not None:
            _normalize_heading(block, decoded.kind == "markdown")
        if kind == "volume":
            if current.blocks():
                entries.append(current)
            current = Entry("volume_head", volume=block)
        elif kind == "chapter":
            if current.kind == "volume_head" and not any(
                item.structural for item in current.body
            ):
                current.kind = "chapter"
                current.heading = block
            else:
                if current.blocks():
                    entries.append(current)
                current = Entry("chapter", heading=block)
        else:
            current.body.append(block)
    if current.blocks():
        entries.append(current)
    if len(entries) > MAX_ENTRIES:
        raise AppError("import.chapter_limit", 422, {"count": len(entries)})
    return entries, sections


def _credited(block: Block) -> int:
    return characters(block.text) - block.added


def _body(entry: Entry) -> str | None:
    paragraphs = [block.text for block in entry.body if block.structural]
    return "\n".join(paragraphs) if paragraphs else None


def _title(heading: str | None, body: str, markdown: bool) -> str | None:
    if heading:
        display, _ = heading_text(heading, markdown)
        marker = (
            CHAPTER.match(display) or SECTION.match(display) or VOLUME.match(display)
        )
        short = display[marker.end() :].strip(" \t—:：、.　") if marker else display
        if title := short or display or heading.strip():
            return title[:200]
    return next(
        (line.strip()[:200] for line in body.splitlines() if line.strip()), None
    )


def _figures(source: int, kept: int, reported: int, added: int) -> Figures:
    return Figures(
        source=source,
        kept=kept,
        reported=reported,
        added=added,
        difference=source - kept - reported,
    )


def _pieces(chapter: Chapter, findings: list[Finding]) -> list[Chapter]:
    body = chapter.text
    if len(body) <= MAX_VERSION:
        return [replace(chapter, source_blocks=())]
    result: list[Chapter] = []
    start = 0
    offsets: list[int] = []
    position = 0
    for block in chapter.source_blocks:
        offsets.append(position)
        position += len(block.text) + 1

    def locate(offset: int) -> SourcePlace:
        if not offsets:
            return chapter.place
        index = max(0, bisect_right(offsets, offset) - 1)
        return chapter.source_blocks[index].place.model_copy(
            update={"column": offset - offsets[index] + 1}
        )

    while len(body) - start > MAX_VERSION:
        upper = start + MAX_VERSION
        end = body.rfind("\n", start + 1, upper + 1)
        if end >= 0:
            next_start = end + 1
        else:
            boundary = max(body.rfind(mark, start, upper) for mark in "。！？.!?；;")
            end = boundary + 1 if boundary >= start else upper
            while end < upper and body[end] in "」』”’）》】":
                end += 1
            if end == upper and body[end] in "」』”’）》】" and end > start + 1:
                end -= 1
                while end > start + 1 and body[end] in "」』”’）》】":
                    end -= 1
            findings.append(
                Finding(
                    kind="paragraph_cut",
                    place=locate(end),
                    entry_id=chapter.entry_id,
                    detail=str(end),
                )
            )
            next_start = end
        result.append(
            _piece(chapter, body[start:end], locate(start), continuation=bool(result))
        )
        start = next_start
    result.append(_piece(chapter, body[start:], locate(start), continuation=True))
    return result


def _piece(
    chapter: Chapter, text: str, place: SourcePlace, *, continuation: bool
) -> Chapter:
    return Chapter(
        chapter.title,
        text,
        None if continuation else chapter.heading,
        None if continuation else chapter.volume_heading,
        chapter.numbered,
        place if continuation else chapter.place,
        continuation,
        chapter.kind,
        chapter.entry_id,
    )


def _combine(*paragraphs: str | None) -> str:
    return "\n".join(value for value in paragraphs if value is not None)


def plan_chapters(
    decoded: Decoded,
    choices: ImportChoices,
) -> tuple[list[EntryPreview], ImportReport, list[Chapter], list[str]]:
    entries, sections = _entries(decoded, choices)
    selected = {entry.id: entry for entry in choices.entries}
    if any(index > len(entries) for index in selected):
        raise invalid_field("body.choices.entries", "reference_missing")
    omitted_volumes: set[int] = set()
    selected_in_volume = False
    for index in range(len(entries), 0, -1):
        choice = selected.get(index)
        if choice is None or choice.placement != "omit":
            selected_in_volume = True
        if entries[index - 1].volume is not None:
            if not selected_in_volume:
                omitted_volumes.add(index)
            selected_in_volume = False
    previews: list[EntryPreview] = []
    findings = list(decoded.findings)
    for source_index in sections:
        section = decoded.blocks[source_index]
        section.findings.append(Finding(kind="sections", place=section.place))
    chapters: list[Chapter] = []
    front: list[str] = []
    pending_volume: tuple[str, SourcePlace, int] | None = None
    pending_body: str | None = None
    pending_blocks: tuple[Block, ...] = ()

    def flush_volume() -> None:
        nonlocal pending_volume, pending_body, pending_blocks
        if pending_volume is not None:
            heading, place, entry_id = pending_volume
            chapters.append(
                Chapter(
                    _title(heading, pending_body or "", decoded.kind == "markdown"),
                    pending_body or "",
                    None,
                    heading,
                    False,
                    place,
                    kind="volume_head",
                    entry_id=entry_id,
                    source_blocks=pending_blocks,
                )
            )
        pending_volume = None
        pending_body = None
        pending_blocks = ()

    for index, entry in enumerate(entries, 1):
        parts = entry.blocks()
        place = parts[0].place if parts else SourcePlace(part="text", line=1)
        choice = selected.get(index, EntryChoice(id=index))
        if (
            (choice.placement == "front_matter" and entry.kind != "front")
            or (choice.placement == "prepend" and entry.kind != "volume_head")
            or (choice.merge and not chapters)
            or (choice.volume_heading is not None and entry.volume is None)
        ):
            raise invalid_field("body.choices.entries", "manuscript_choice")
        body = _body(entry)
        body_blocks = tuple(block for block in entry.body if block.structural)
        heading = entry.heading.text if entry.heading is not None else None
        volume = entry.volume.text if entry.volume is not None else None
        entry_findings = [
            item.model_copy(update={"entry_id": index})
            for block in parts
            for item in block.findings
        ]
        credited = sum(_credited(block) for block in parts)
        added = sum(block.added for block in parts)
        if choice.placement == "omit":
            excluded = [
                block
                for block in parts
                if block is not entry.volume or index in omitted_volumes
            ]
            if excluded:
                amount = sum(_credited(block) for block in excluded)
                entry_findings.append(
                    Finding(
                        kind="excluded",
                        place=excluded[0].place.model_copy(
                            update={
                                "end": excluded[-1].place.line
                                or excluded[-1].place.paragraph,
                            }
                        ),
                        entry_id=index,
                        text=(
                            _combine(volume, heading)
                            if index in omitted_volumes
                            else heading
                        ),
                        characters=amount,
                    )
                )
                credited -= amount
                added -= sum(block.added for block in excluded)
        for block, original_heading, corrected in (
            (
                entry.volume,
                volume,
                choice.volume_heading if index not in omitted_volumes else None,
            ),
            (
                entry.heading,
                heading,
                choice.heading if choice.placement != "omit" else None,
            ),
        ):
            if corrected is None or corrected == original_heading:
                continue
            if block is not None:
                amount = _credited(block)
                entry_findings.append(
                    Finding(
                        kind="corrected_heading",
                        place=block.place,
                        entry_id=index,
                        text=original_heading,
                        characters=amount,
                    )
                )
                credited -= amount
                added -= block.added
            added += characters(corrected)
            if block is not None and block is entry.volume:
                volume = corrected
            else:
                heading = corrected

        figures = _figures(
            sum(block.source for block in parts),
            credited,
            sum(item.characters for item in entry_findings),
            added,
        )
        previews.append(
            EntryPreview(
                id=index,
                kind=entry.kind,
                heading=heading,
                volume_heading=volume,
                first_line=(body or "").partition("\n")[0][:240],
                place=place,
                figures=figures,
            )
        )
        findings.extend(entry_findings)

        heading_blocks = (
            (Block(heading, entry.heading.place if entry.heading else place, 0),)
            if heading is not None
            else ()
        )
        if choice.merge:
            previous = chapters[-1]
            if volume is not None:
                flush_volume()
                previous = chapters[-1]
            inherited = pending_volume[0] if pending_volume is not None else None
            inherited_blocks = (
                (Block(pending_volume[0], pending_volume[1], 0),)
                if pending_volume is not None
                else ()
            )
            volume_blocks = (
                (Block(volume, entry.volume.place if entry.volume else place, 0),)
                if volume is not None
                else ()
            )
            chapters[-1] = Chapter(
                previous.title,
                _combine(previous.text, inherited, pending_body, volume, heading, body),
                previous.heading,
                previous.volume_heading,
                previous.numbered,
                previous.place,
                kind=previous.kind,
                entry_id=previous.entry_id,
                source_blocks=(
                    *(previous.source_blocks or (Block("", previous.place, 0),)),
                    *inherited_blocks,
                    *pending_blocks,
                    *volume_blocks,
                    *heading_blocks,
                    *body_blocks,
                ),
            )
            pending_volume = None
            pending_body = None
            pending_blocks = ()
            continue
        if volume is not None and index not in omitted_volumes:
            flush_volume()
            pending_volume = volume, place, index
        if choice.placement == "omit":
            continue
        if choice.placement == "front_matter":
            front.append(_combine(heading, body))
            continue
        if choice.placement == "prepend":
            pending_body = _combine(heading, body)
            pending_blocks = (*heading_blocks, *body_blocks)
            continue
        volume_heading = pending_volume[0] if pending_volume is not None else None
        numbered = entry.kind == "chapter"
        chapters.append(
            Chapter(
                _title(
                    heading or volume_heading, body or "", decoded.kind == "markdown"
                ),
                _combine(pending_body, body),
                heading,
                volume_heading,
                numbered,
                place,
                kind=entry.kind,
                entry_id=index,
                source_blocks=(*pending_blocks, *body_blocks),
            )
        )
        pending_volume = None
        pending_body = None
        pending_blocks = ()
    flush_volume()
    chapters = [piece for chapter in chapters for piece in _pieces(chapter, findings)]
    total = _figures(
        decoded.source,
        sum(entry.figures.kept for entry in previews),
        sum(item.characters for item in findings),
        sum(entry.figures.added for entry in previews),
    )
    report = ImportReport(
        figures=total,
        entries_with_difference=[
            entry.id for entry in previews if entry.figures.difference
        ],
        difference_outside_entries=total.difference
        - sum(entry.figures.difference for entry in previews),
        findings=findings,
        sections_inside_chapters=len(sections),
        entries=previews,
    )
    return previews, report, chapters, front
