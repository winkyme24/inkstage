import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

type ScreenplayLineKind = Literal["scene", "action", "speech", "transition"]

COLON = re.compile(r"[:：]")
ASIDE = re.compile(r"^(?:（([^）]*)）|\(([^)]*)\))")
SIGN = re.compile(r"^(?:墙上|门上|牌上|纸上|屏幕上).*(?:写着|贴着|印着|刻着|显示)$")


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
    for number, raw in enumerate(text.splitlines(keepends=True), start=1):
        line = raw.strip()
        if line.startswith(("场景：", "场景:")):
            lines.append(ScreenplayLine("scene", raw))
        elif line.startswith("【") and line.endswith("】"):
            lines.append(ScreenplayLine("transition", raw))
        elif line.startswith("△") or not (colon := COLON.search(line)):
            lines.append(ScreenplayLine("action", raw))
        else:
            name = line[: colon.start()].strip()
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
            words = line[colon.end() :]
            aside = None
            if match := ASIDE.match(words):
                aside = next(group for group in match.groups() if group is not None)
                words = words[match.end() :]
            known.add(name)
            lines.append(ScreenplayLine("speech", raw, name, aside, words))
    return ScreenplayReading(tuple(lines), tuple(doubtful))
