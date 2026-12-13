import re
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from app.outputs.contracts import NumberNotice

_DIGITS = "零一二三四五六七八九"
_SMALL = {"十": 10, "百": 100, "千": 1000}
_LARGE = {"万": 10**4, "亿": 10**8, "兆": 10**12, "京": 10**16}
_NUMERAL = r"[0-9零〇一二两三四五六七八九十百千万亿兆京]{1,32}"
_CHAPTER = re.compile(rf"\s*第({_NUMERAL})[章回节集]")
_VOLUME = re.compile(rf"\s*(?:第({_NUMERAL})[卷部]|[卷部]({_NUMERAL}))")


def chinese_number(number: int) -> str:
    if number == 0:
        return _DIGITS[0]
    if number >= 10**20:
        return str(number)
    sections: list[str] = []
    gap = False
    for scale, unit in [(scale, unit) for unit, scale in reversed(_LARGE.items())] + [
        (1, "")
    ]:
        section, number = divmod(number, scale)
        if not section:
            gap = bool(sections)
            continue
        if sections and (gap or section < 1000):
            sections.append(_DIGITS[0])
        omit_one = not sections and 10 <= section < 20
        for divisor, suffix in [(1000, "千"), (100, "百"), (10, "十"), (1, "")]:
            digit, section = divmod(section, divisor)
            if digit:
                if not (omit_one and divisor == 10):
                    sections.append(_DIGITS[digit])
                sections.append(suffix)
            elif section and sections and not sections[-1].endswith("零"):
                sections.append(_DIGITS[0])
        sections.append(unit)
        gap = False
    return "".join(sections)


def authored_number(heading: str, kind: Literal["chapter", "volume"]) -> int | None:
    match = (_CHAPTER if kind == "chapter" else _VOLUME).match(heading)
    if match is None:
        return None
    raw = next(group for group in match.groups() if group is not None)
    if raw.isascii():
        return int(raw)
    normalized = raw.replace("两", "二").replace("〇", "零")
    total = section = digit = 0
    for char in normalized:
        if char in _DIGITS:
            digit = _DIGITS.index(char)
        elif char in _SMALL:
            section += (digit or 1) * _SMALL[char]
            digit = 0
        elif char in _LARGE:
            total += (section + digit) * _LARGE[char]
            section = digit = 0
        else:
            return None
    value = total + section + digit
    canonical = chinese_number(value)
    if normalized == canonical or (
        canonical.startswith("十") and normalized == "一" + canonical
    ):
        return value
    return None


@dataclass
class HeadingCounter:
    kind: Literal["chapter", "volume"]
    word: str
    numerals: Literal["chinese", "arabic"]
    next_number: int
    used: set[int] = field(default_factory=set)

    def heading(
        self,
        identifier: UUID,
        own_heading: str | None,
        title: str,
        numbered: bool | None,
        notices: list[NumberNotice],
    ) -> str:
        if own_heading is not None:
            number = authored_number(own_heading, self.kind)
            if number is not None:
                if number in self.used or number != self.next_number:
                    notices.append(
                        NumberNotice(
                            scene_id=identifier,
                            kind=self.kind,
                            reason="repeated" if number in self.used else "skipped",
                            expected=self.next_number,
                            actual=number,
                        )
                    )
                self.used.add(number)
                self.next_number = number + 1
            return own_heading
        if numbered is False:
            return title
        formatted = (
            chinese_number(self.next_number)
            if self.numerals == "chinese"
            else str(self.next_number)
        )
        self.used.add(self.next_number)
        self.next_number += 1
        prefix = formatted if self.word == "none" else f"第{formatted}{self.word}"
        return f"{prefix}　{title}"
