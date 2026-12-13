import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

type ScreenplayLineKind = Literal["scene", "action", "speech", "transition"]

COLON = re.compile(r"[:：]")
PARENTHESES = r"(?:（([^（）]*)）|\(([^()]*)\))"
ASIDE = re.compile(PARENTHESES)
SPEAKER_ASIDE = re.compile(PARENTHESES + r"\s*[:：]")
LINES = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$")
SIGN = re.compile(
    r"^(?:墙上|门上|牌上|纸上|屏幕上|告示上|信上).*(?:写着|写道|贴着|印着|刻着|显示)$"
)


@dataclass(frozen=True)
class ScreenplayLine:
    kind: ScreenplayLineKind
    raw: str = field(repr=False)
    speaker: str | None = field(default=None, repr=False)
    aside: str | None = field(default=None, repr=False)
    words: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ScreenplayReading:
    lines: tuple[ScreenplayLine, ...] = field(repr=False)
    doubtful_lines: tuple[int, ...]


def read_screenplay(text: str, people: Iterable[str] = ()) -> ScreenplayReading:
    known = set(people)
    lines: list[ScreenplayLine] = []
    doubtful = []
    for number, physical_line in enumerate(LINES.finditer(text), start=1):
        raw = physical_line[0]
        line = raw.rstrip("\r\n").lstrip()
        if re.match(r"^场景\s*[:：]", line):
            lines.append(ScreenplayLine("scene", raw))
        elif line.startswith("【") and line.rstrip().endswith("】"):
            lines.append(ScreenplayLine("transition", raw))
        elif line.startswith("△") or not (colon := COLON.search(line)):
            lines.append(ScreenplayLine("action", raw))
        else:
            direction = SPEAKER_ASIDE.search(line)
            aside = None
            name = line[: colon.start()].strip()
            words = line[colon.end() :]
            if direction is not None and direction.start() < colon.start():
                name = line[: direction.start()].strip()
                aside = direction[1] if direction[1] is not None else direction[2]
                words = line[direction.end() :]
            if name not in known:
                doubtful.append(number)
            short_name = (
                1 <= len(name) <= 6
                and not any(unicodedata.category(char).startswith("P") for char in name)
                and SIGN.fullmatch(name) is None
            )
            if name not in known and not short_name:
                lines.append(ScreenplayLine("action", raw))
                continue
            if aside is None and (match := ASIDE.match(words.lstrip(" \t"))):
                aside = next(group for group in match.groups() if group is not None)
                words = words.lstrip(" \t")[match.end() :]
            known.add(name)
            lines.append(ScreenplayLine("speech", raw, name, aside, words))
    return ScreenplayReading(tuple(lines), tuple(doubtful))
