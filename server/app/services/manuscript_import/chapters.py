from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Literal

from app.core.app_error import AppError, invalid_field
from app.outputs.headings import authored_number
from app.services.manuscript_import.reader_data import (
    MAX_ENTRIES,
    MAX_FINDINGS,
    MAX_VERSION,
    Block,
    Chapter,
    Decoded,
    EntryChoice,
    EntryPreview,
    Figures,
    Finding,
    HeadingCandidate,
    ImportChoices,
    ImportReport,
    ManuscriptEntryKind,
    SourcePlace,
    characters,
)

NUM = "0-9０-９一二三四五六七八九十百千万萬零〇两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰仟廿卅"
VOLUME = re.compile(rf"^(?:第[{NUM}]+[卷部]|卷[{NUM}]+)")
NUMBERED = re.compile(rf"^(?:第[{NUM}]+[章回]|Chapter\s+[0-9]+)", re.IGNORECASE)
SPECIAL = re.compile(rf"^(?:楔子|引子|序章|序言|序|尾声|后记|番外[{NUM}]*)")
SECTION = re.compile(rf"^(?:第[{NUM}]+节|[（(][{NUM}]+[）)]|[{NUM}]+、|[0-9]+\.)")
DELIMITERS = "：:、.．·-—"
CHAPTER_DELIMITERS = DELIMITERS + "，,｡–－"
NUMBER_END = "。，,.．｡"
NUMBER_PROSE = NUMBER_END + "“”‘’「」『』\"'"
SENTENCE_END = "。．.，,！？!?｡"
MARKDOWN_PREFIX = re.compile(r"^\s{0,3}(#{1,6})[ \t]++")
CLOSING_SIGNS = "」』”’）》】"
MAX_QUOTE_LOOKBACK = 64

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


def _markdown_heading(text: str) -> tuple[int, int, int, int] | None:
    match = MARKDOWN_PREFIX.match(text)
    if match is None:
        return None
    title_start = match.end()
    title_end = len(text) - text.endswith("\n")
    if title_start == title_end:
        # A whitespace-only title formerly kept one space when there was room.
        if title_start - match.end(1) < 2:
            return None
        title_start -= 1
    if text.find("\n", title_start, title_end) != -1:
        return None
    return match.start(1), len(match[1]) - 1, title_start, title_end


def heading_text(text: str, markdown: bool) -> tuple[str, int | None]:
    if markdown and (parts := _markdown_heading(text)) is not None:
        _, level, start, end = parts
        return text[start:end].strip(), level
    return text.strip(), None


def _literal_heading(text: str, *, styled: bool = False) -> tuple[Heading | None, bool]:
    patterns: tuple[tuple[re.Pattern[str], Heading], ...] = (
        (VOLUME, "volume"),
        (NUMBERED, "chapter"),
        (SPECIAL, "chapter"),
        (SECTION, "section"),
    )
    for pattern, kind in patterns:
        match = pattern.match(text)
        if not match:
            continue
        rest = text[match.end() :]
        separated = not rest or rest[0].isspace() or rest[0] in DELIMITERS
        if styled:
            return kind, False
        if pattern is NUMBERED:
            if len(text) > 40 or "\n" in text or text.endswith(tuple(NUMBER_END)):
                return None, True
            if not rest or rest[0].isspace() or rest[0] in CHAPTER_DELIMITERS:
                return kind, False
            if any(mark in rest for mark in NUMBER_PROSE) or (
                match[0].endswith("回") and rest.startswith("合")
            ):
                return None, True
            return kind, True
        if (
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
            and not (kind == "volume" and VOLUME.match(rest.lstrip(" \t、，,")))
        ):
            return kind, False
        return None, True
    return None, False


def _numbered(text: str) -> tuple[str, int] | None:
    match = NUMBERED.match(text)
    if match is None:
        return None
    prefix = match[0]
    if prefix.startswith("第"):
        number = authored_number(prefix, "chapter")
        return (prefix[-1], number) if number is not None else None
    digits = prefix.split()[-1]
    return ("chapter", int(digits)) if len(digits) <= 32 else None


@dataclass(slots=True)
class NumberedLine:
    index: int
    number: int
    strong: bool
    prose: bool
    previous: NumberedLine | None = None
    score: tuple[int, int, int] = (0, 0, 0)


def _chapter_row(
    lines: list[NumberedLine], *, after_volume: bool, previous_number: int | None
) -> tuple[set[int], bool]:
    ranks = {
        number: rank
        for rank, number in enumerate(sorted({line.number for line in lines}), 1)
    }
    best: list[NumberedLine | None] = [None] * (len(ranks) + 1)
    singles: dict[int, NumberedLine] = {}

    def better(line: NumberedLine, previous: NumberedLine | None) -> bool:
        return previous is None or line.score > previous.score

    def extend(line: NumberedLine, start: NumberedLine | None) -> NumberedLine:
        length, strong, prose = start.score if start else (0, 0, 0)
        return replace(
            line,
            previous=start,
            score=(length + 1, strong + line.strong, prose + line.prose),
        )

    # The prefix tree finds the strongest row ending at a smaller number.
    # Keep a separate first occurrence at each number to allow one repeat.
    last = lines[0]
    for line in lines:
        rank = ranks[line.number]
        cursor = rank - 1
        previous = None
        while cursor:
            candidate = best[cursor]
            if candidate is not None and better(candidate, previous):
                previous = candidate
            cursor -= cursor & -cursor

        single = extend(line, previous)
        earlier = singles.get(rank)
        if better(single, earlier):
            singles[rank] = single
        line = (
            extend(line, earlier)
            if earlier is not None and better(earlier, previous)
            else single
        )
        if better(line, last):
            last = line
        while rank < len(best):
            if better(line, best[rank]):
                best[rank] = line
            rank += rank & -rank
    if last.score[0] == 1:
        return {
            line.index
            for line in lines
            if line.strong
            or (after_volume and line.number == 1)
            or (previous_number is not None and line.number == previous_number + 1)
        }, False
    picked = set()
    current: NumberedLine | None = last
    while current is not None:
        picked.add(current.index)
        current = current.previous
    return picked, True


def _heading_kinds(
    decoded: Decoded, choices: ImportChoices
) -> tuple[dict[int, Heading], list[int]]:
    headings: dict[int, Heading] = {}
    levels: dict[int, int] = {}
    styled_chapters: list[int] = []
    protected: set[int] = set()
    doubtful: set[int] = set()
    ambiguous_numbers: set[int] = set()
    titles: dict[int, str] = {}
    cosmetic_title: int | None = None
    markdown = decoded.kind == "markdown"
    for index, block in enumerate(decoded.blocks):
        if not block.structural or block.contents:
            continue
        title, markdown_level = heading_text(block.text, markdown)
        depth = block.style_level if block.style_level is not None else markdown_level
        kind, uncertain = _literal_heading(title, styled=depth is not None)
        if kind is not None or uncertain or depth is not None:
            titles[index] = title
        if choices.marker is not None and title == choices.marker:
            if kind not in {"chapter", "volume"} and depth is None:
                protected.add(index)
            titles[index] = title
            headings[index] = "chapter"
            continue
        if uncertain:
            doubtful.add(index)
        if kind is not None:
            headings[index] = kind
            if uncertain:
                ambiguous_numbers.add(index)
            if kind == "chapter" and depth is not None:
                styled_chapters.append(depth)
            if depth is not None:
                protected.add(index)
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
            cosmetic_title = first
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

    contents, with_prose = _contents(
        decoded,
        headings,
        titles,
        cosmetic_title,
        ambiguous_numbers,
    )
    for index in contents:
        headings.pop(index, None)
        doubtful.discard(index)
    _confirm_chapter_rows(
        decoded, headings, titles, protected, ambiguous_numbers, with_prose, doubtful
    )

    if choices.one_chapter:
        headings.clear()
    else:
        if cosmetic_title is not None:
            _normalize_heading(decoded.blocks[cosmetic_title], markdown=True)
        if choices.doubtful_headings == "heading":
            for index in doubtful:
                headings[index] = _candidate_kind(titles[index])
        for index in contents:
            decoded.blocks[index].findings.append(
                Finding(kind="contents", place=decoded.blocks[index].place)
            )
    _apply_heading_choices(decoded, choices, headings, titles, doubtful)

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
    titles: dict[int, str],
    cosmetic_title: int | None,
    ambiguous: set[int],
) -> tuple[set[int], set[int]]:
    runs: list[tuple[list[int], bool, bool]] = []
    run: list[int] = []
    seen_prose = False
    with_prose: set[int] = set()
    for index, block in enumerate(decoded.blocks):
        if not block.structural or not block.text.strip() or index == cosmetic_title:
            continue
        if headings.get(index) in {"volume", "chapter"}:
            run.append(index)
            continue
        if run:
            with_prose.add(run[-1])
            runs.append((run, not seen_prose, True))
            run = []
        if block.text.strip().casefold() not in {
            "目录",
            "目錄",
            "contents",
            "table of contents",
        }:
            seen_prose = True
    if run:
        runs.append((run, not seen_prose, False))

    ordered = [index for run, _, _ in runs for index in run]
    names = [titles[index].casefold() for index in ordered]
    starts: dict[tuple[str, str], list[int]] = defaultdict(list)
    missing_prose = [0]
    for offset, index in enumerate(ordered):
        missing_prose.append(
            missing_prose[-1]
            + (headings[index] == "chapter" and index not in with_prose)
        )
        if offset and missing_prose[offset + 1] == missing_prose[offset - 1]:
            starts[names[offset - 1], names[offset]].append(offset - 1)

    def repeats(start: int, stop: int) -> bool:
        size = stop - start
        if size < 2:
            return False
        candidates = starts[names[start], names[start + 1]]
        for offset in candidates[bisect_right(candidates, start) :]:
            end = offset + size
            if (
                end <= len(names)
                and missing_prose[end] == missing_prose[offset]
                and names[offset:end] == names[start:stop]
            ):
                return True
        return False

    contents: set[int] = set()
    offset = 0
    for run, leading, followed_by_text in runs:
        stop = offset + len(run)
        if len(run) >= 2:
            # The last heading can own the following prose. A volume directly
            # above that heading is part of the same opening.
            prefix = len(run) - int(followed_by_text)
            if (
                followed_by_text
                and headings[run[-1]] == "chapter"
                and prefix
                and headings[run[prefix - 1]] == "volume"
            ):
                prefix -= 1
            if repeats(offset, stop):
                contents.update(run)
            chapter_lines = [index for index in run if headings[index] == "chapter"]
            chapter_numbers = [_numbered(titles[index]) for index in chapter_lines]
            sequential = any(
                first is not None and second == (first[0], first[1] + 1)
                for first, second in pairwise(chapter_numbers)
            )
            if repeats(offset, offset + prefix) or (
                leading
                and len(chapter_lines) >= 2
                and (sequential or not ambiguous.intersection(chapter_lines))
            ):
                contents.update(run[:prefix])
        offset = stop
    return contents, with_prose


def _confirm_chapter_rows(
    decoded: Decoded,
    headings: dict[int, Heading],
    titles: dict[int, str],
    protected: set[int],
    ambiguous: set[int],
    with_prose: set[int],
    doubtful: set[int],
) -> None:
    rows: dict[str, list[NumberedLine]] = defaultdict(list)
    previous_numbers: dict[str, int] = {}
    specials: list[int] = []
    after_volume = False

    def finish() -> None:
        numbers = [line.index for row in rows.values() for line in row]
        first, last = (min(numbers), max(numbers)) if numbers else (-1, -1)
        results = [
            (
                family,
                row,
                *_chapter_row(
                    row,
                    after_volume=after_volume,
                    previous_number=previous_numbers.get(family),
                ),
            )
            for family, row in rows.items()
        ]
        confirmed = {
            line.index: line.number
            for _, row, accepted, sequence in results
            if sequence
            for line in row
            if line.index in accepted
        }
        anchors = sorted(confirmed)
        for family, row, accepted, sequence in results:
            previous = None
            seen_numbers: set[int] = set()
            for line in row:
                fits = line.index in accepted
                if fits and anchors and not sequence and not line.strong:
                    at = bisect_right(anchors, line.index)
                    fits = (
                        at == 0 or line.number == confirmed[anchors[at - 1]] + 1
                    ) and (
                        at == len(anchors) or line.number == confirmed[anchors[at]] - 1
                    )
                if fits or line.strong:
                    doubtful.discard(line.index)
                    previous_numbers[family] = line.number
                else:
                    headings.pop(line.index)
                    doubtful.add(line.index)
                if sequence or line.strong:
                    number = line.number
                    block = decoded.blocks[line.index]
                    if number in seen_numbers:
                        block.findings.append(
                            Finding(
                                kind="chapter_number_repeated",
                                place=block.place,
                                detail=str(number),
                            )
                        )
                    if previous is not None and number < previous:
                        block.findings.append(
                            Finding(
                                kind="chapter_number_out_of_order",
                                place=block.place,
                                detail=f"{previous} → {number}",
                            )
                        )
                    elif previous is not None and number > previous + 1:
                        block.findings.append(
                            Finding(
                                kind="chapter_number_gap",
                                place=block.place,
                                detail=f"{previous} → {number}",
                            )
                        )
                    previous = number
                    seen_numbers.add(number)
        for index in specials:
            title = titles[index]
            match = SPECIAL.match(title)
            if (
                match
                and title != match[0]
                and (first < index < last or title.endswith("……"))
            ):
                headings.pop(index)
                doubtful.add(index)
        rows.clear()
        specials.clear()

    for index, kind in sorted(headings.items()):
        if kind == "volume":
            finish()
            after_volume = True
        elif kind == "chapter":
            if (number := _numbered(titles[index])) is not None:
                family, value = number
                rows[family].append(
                    NumberedLine(
                        index,
                        value,
                        index not in ambiguous,
                        index in with_prose,
                    )
                )
            elif index not in protected:
                specials.append(index)
    finish()


def _candidate_kind(title: str) -> Heading:
    return "volume" if VOLUME.match(title) else "chapter"


def _apply_heading_choices(
    decoded: Decoded,
    choices: ImportChoices,
    headings: dict[int, Heading],
    titles: dict[int, str],
    doubtful: set[int],
) -> None:
    overrides = {item.location(): item.heading for item in choices.headings}
    for index, block in enumerate(decoded.blocks):
        location = block.place.part, block.place.line, block.place.paragraph
        if location not in overrides or not block.structural or not block.text.strip():
            continue
        title = titles.setdefault(
            index, heading_text(block.text, decoded.kind == "markdown")[0]
        )
        if overrides.pop(location):
            headings[index] = _candidate_kind(title)
            block.findings = [
                item for item in block.findings if item.kind != "contents"
            ]
        else:
            headings.pop(index, None)
        doubtful.discard(index)
    if overrides:
        raise invalid_field("body.choices.headings", "reference_missing")
    if len(titles) > MAX_FINDINGS:
        raise AppError("import.finding_limit", 422, {"count": MAX_FINDINGS})
    sections_as_chapters = (
        choices.sections_as_chapters or "chapter" not in headings.values()
    )
    for index, title in sorted(titles.items()):
        place = decoded.blocks[index].place
        kind = headings.get(index)
        is_heading = kind is not None and (kind != "section" or sections_as_chapters)
        if index in doubtful and index not in headings:
            decoded.blocks[index].findings.append(
                Finding(kind="doubtful_heading", place=place, text=title[:240])
            )
        decoded.heading_candidates.append(
            HeadingCandidate(
                place=place,
                text=title[:240],
                status="heading"
                if is_heading
                else "doubtful"
                if index in doubtful and choices.doubtful_headings == "auto"
                else "text",
            )
        )


def _normalize_heading(block: Block, markdown: bool) -> None:
    if markdown and (parts := _markdown_heading(block.text)) is not None:
        marker, _, start, end = parts
        prefix = block.text[marker:start]
        block.text = block.text[:marker] + block.text[start:end]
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
    after_heading = False
    for index, block in enumerate(decoded.blocks):
        kind = headings.get(index)
        if kind is not None:
            _normalize_heading(block, decoded.kind == "markdown")
            after_heading = True
        if kind == "volume":
            if current.blocks():
                entries.append(current)
            current = Entry("volume_head", volume=block)
        elif kind == "chapter":
            if current.kind == "volume_head" and not any(
                item.structural and item.text.strip() for item in current.body
            ):
                for item in current.body:
                    if item.structural:
                        _report_separator(item)
                current.kind = "chapter"
                current.heading = block
            else:
                if current.blocks():
                    entries.append(current)
                current = Entry("chapter", heading=block)
        else:
            if after_heading and block.structural:
                after_heading = False
                if not block.text.strip():
                    _report_separator(block)
            current.body.append(block)
    if current.blocks():
        entries.append(current)
    if len(entries) > MAX_ENTRIES:
        raise AppError("import.chapter_limit", 422, {"count": len(entries)})
    return entries, sections


def _report_separator(block: Block) -> None:
    block.findings.append(
        Finding(
            kind="heading_separator",
            place=block.place,
            text=block.text or None,
            characters=_credited(block),
        )
    )
    block.text = ""
    block.added = 0
    block.structural = False


def _credited(block: Block) -> int:
    return characters(block.text) - block.added


def _body(entry: Entry) -> str | None:
    paragraphs = [block.text for block in entry.body if block.structural]
    return "\n".join(paragraphs) if paragraphs else None


def _title(heading: str | None, body: str, markdown: bool) -> str | None:
    if heading:
        display, _ = heading_text(heading, markdown)
        marker = (
            NUMBERED.match(display)
            or SPECIAL.match(display)
            or SECTION.match(display)
            or VOLUME.match(display)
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
            while end < upper and body[end] in CLOSING_SIGNS:
                end += 1
            if end == upper and body[end] in CLOSING_SIGNS:
                lower = max(start + 1, upper - MAX_QUOTE_LOOKBACK)
                while end > lower and body[end] in CLOSING_SIGNS:
                    end -= 1
                # Long runs may cross a cut. Always leave enough progress.
                if end == lower and body[end] in CLOSING_SIGNS and lower > start + 1:
                    end = upper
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
                first_line=next(
                    (
                        line[:240]
                        for block in body_blocks
                        for line in block.text.split("\n")
                        if line.strip()
                    ),
                    "",
                ),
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
