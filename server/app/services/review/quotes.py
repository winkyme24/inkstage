import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field

from .limits import MAX_PARTS, MAX_SPAN

QUOTES = frozenset("“”‘’「」『』«»\"'")
DASHES = frozenset("—–―‐－~〜～-")
DOTS = frozenset("·•・‧")
ZERO_WIDTH = frozenset("\u200b\u200c\u200d\u2060\ufeff\u180e")
LINE_BREAK = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


@dataclass(frozen=True)
class Normalized:
    text: str = field(repr=False)
    starts: list[int] = field(repr=False)
    ends: list[int] = field(repr=False)


def normalize(text: str) -> Normalized:
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    previous = ""
    for index, original in enumerate(text):
        # Keep an authored ellipsis in its own run even though NFKC expands it.
        compatible = (
            original if original in "…⋯" else unicodedata.normalize("NFKC", original)
        )
        for char in compatible:
            if char.isspace() or char in ZERO_WIDTH:
                continue
            if char in QUOTES:
                char = '"'
            elif char in DASHES:
                char = "-"
            elif char in "。｡．":
                char = "."
            elif char in "…⋯":
                char = "…"
            elif char in DOTS:
                char = "·"
            if char == previous and char in "-….":
                if char == ".":
                    chars[-1] = "…"
                ends[-1] = index + 1
                continue
            chars.append(char)
            starts.append(index)
            ends.append(index + 1)
            previous = char
    return Normalized("".join(chars), starts, ends)


@dataclass(frozen=True)
class Paragraph:
    n: int
    start: int
    text: str = field(repr=False)
    normalized: Normalized = field(repr=False)


def paragraphs(text: str) -> list[Paragraph]:
    result: list[Paragraph] = []
    start = 0
    for match in LINE_BREAK.finditer(text):
        line = text[start : match.start()]
        if line.strip():
            result.append(Paragraph(len(result) + 1, start, line, normalize(line)))
        start = match.end()
    line = text[start:]
    if line.strip():
        result.append(Paragraph(len(result) + 1, start, line, normalize(line)))
    return result


@dataclass(frozen=True)
class Location:
    paragraph: int
    start: int
    end: int
    ambiguous: bool


def occurrences(text: str, quote: str) -> list[int]:
    starts = []
    index = text.find(quote)
    while index != -1:
        starts.append(index)
        index = text.find(quote, index + 1)
    return starts


def skipped_spans(text: str, parts: list[str]) -> list[tuple[int, int]]:
    positions = [occurrences(text, part) for part in parts]
    spans: list[tuple[int, int]] = []
    for start in positions[0]:
        end = start + len(parts[0])
        for part, starts in zip(parts[1:-1], positions[1:-1], strict=True):
            index = bisect_left(starts, end)
            if index == len(starts):
                break
            end = starts[index] + len(part)
        else:
            final = positions[-1]
            length = len(parts[-1])
            first = bisect_left(final, end)
            for position in final[first : first + 2 - len(spans)]:
                if position + length > start + MAX_SPAN:
                    break
                spans.append((start, position + length))
            # Only the first span and whether a second exists affect selection.
            if len(spans) == 2:
                break
    return spans


def locate(
    lines: list[Paragraph], quote: str, hint: int, minimum: int
) -> Location | None:
    if len(quote) < minimum:
        return None
    matches = [
        (line, start, start + len(quote))
        for line in lines
        for start in occurrences(line.normalized.text, quote)
    ]
    if not matches:
        parts = quote.split("…")
        if 2 <= len(parts) <= MAX_PARTS and all(len(part) >= minimum for part in parts):
            matches = [
                (line, start, end)
                for line in lines
                for start, end in skipped_spans(line.normalized.text, parts)
            ]
    if not matches:
        return None
    line, start, end = min(
        matches, key=lambda item: (abs(item[0].n - hint), item[0].n, item[1], item[2])
    )
    matching_hint = sum(candidate.n == hint for candidate, _, _ in matches)
    return Location(
        line.n,
        line.start + line.normalized.starts[start],
        line.start + line.normalized.ends[end - 1],
        len(matches) > 1 and matching_hint != 1,
    )


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
