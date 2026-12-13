from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from uuid import UUID

if TYPE_CHECKING:
    from app.outputs.contracts import NumberNotice

_DIGITS = "零一二三四五六七八九"
_SMALL = {"十": 10, "百": 100, "千": 1000}
_LARGE = {"万": 10**4, "亿": 10**8, "兆": 10**12, "京": 10**16}
_CHINESE_DIGITS = str.maketrans(
    "〇两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰仟萬億",
    "零二二一二二三三四五六六七八九十百千万亿",
)
_NUMBER_SIGNS = frozenset(
    _DIGITS + "廿卅" + "".join(_SMALL) + "".join(_LARGE) + "IVXLCDMivxlcdm+-−－＋,.，．"
) | frozenset(map(chr, _CHINESE_DIGITS))
_NON_HEADINGS = ("回合", "节课", "部分")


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


def _number_token(heading: str, kind: Literal["chapter", "volume"]) -> str | None:
    start = heading.lstrip()
    prefix = kind == "volume" and start.startswith(("卷", "部"))
    if not prefix and not start.startswith("第"):
        return None
    end = 1
    while end < len(start):
        char = start[end]
        sign = char in _NUMBER_SIGNS and (not prefix or not char.isascii())
        if not (char.isdecimal() or char.isspace() or sign):
            break
        end += 1
    if not prefix:
        suffixes = "章回节集" if kind == "chapter" else "卷部"
        ending = start[end:]
        if not ending or ending[0] not in suffixes or ending.startswith(_NON_HEADINGS):
            return None
    token = "".join(start[1:end].split())
    return token or None


def _parse_number(token: str) -> int | None:
    # Bound conversion even when the author entered a long numeral-like string.
    if len(token) > 32:
        return None
    if token.isdecimal():
        return int(token)
    normalized = token.translate(_CHINESE_DIGITS)
    if normalized.startswith(("廿", "卅")):
        normalized = ("二十" if normalized[0] == "廿" else "三十") + normalized[1:]
    if all(char in _DIGITS for char in normalized):
        return int("".join(str(_DIGITS.index(char)) for char in normalized))
    total = section = 0
    digit: int | None = None
    large_limit = 10**20
    small_limit = 10_000
    gap = False
    for char in normalized:
        if char == "零":
            if digit is not None or gap or not (total or section):
                return None
            gap = True
            continue
        if char in _DIGITS:
            if digit is not None:
                return None
            digit = _DIGITS.index(char)
        elif char in _SMALL:
            unit = _SMALL[char]
            if unit >= small_limit or (gap and digit is None):
                return None
            section += (digit if digit is not None else 1) * unit
            small_limit = unit
            digit = None
            gap = False
        elif char in _LARGE:
            unit = _LARGE[char]
            value = section + (digit or 0)
            if not value or unit >= large_limit:
                return None
            total += value * unit
            large_limit = unit
            small_limit = 10_000
            section = 0
            digit = None
            gap = False
        else:
            return None
    if (gap and digit is None) or (digit is not None and small_limit > 10 and not gap):
        return None
    return total + section + (digit or 0) or None


def authored_number(heading: str, kind: Literal["chapter", "volume"]) -> int | None:
    token = _number_token(heading, kind)
    return _parse_number(token) if token is not None else None


@dataclass
class HeadingCounter:
    kind: Literal["chapter", "volume"]
    word: str
    numerals: Literal["chinese", "arabic"]
    next_number: int
    used: set[int] = field(default_factory=set)
    has_authored_number: bool = False

    def heading(
        self,
        identifier: UUID,
        own_heading: str | None,
        title: str,
        numbered: bool | None,
        notices: list[NumberNotice],
    ) -> tuple[str, int | None]:
        from app.outputs.contracts import NumberNotice

        if own_heading is not None:
            token = _number_token(own_heading, self.kind)
            number = _parse_number(token) if token is not None else None
            if token is not None:
                if number is None:
                    notices.append(
                        NumberNotice(
                            scene_id=identifier,
                            kind=self.kind,
                            reason="unreadable",
                            expected=self.next_number,
                            actual=None,
                        )
                    )
                else:
                    self._count(
                        identifier, number, notices, check_skip=self.has_authored_number
                    )
                    self.has_authored_number = True
            return own_heading, number
        if numbered is False:
            return title, None
        number = self.next_number
        formatted = (
            chinese_number(number) if self.numerals == "chinese" else str(number)
        )
        self._count(identifier, number, notices)
        prefix = formatted if self.word == "none" else f"第{formatted}{self.word}"
        return f"{prefix}　{title}", number

    def _count(
        self,
        identifier: UUID,
        number: int,
        notices: list[NumberNotice],
        *,
        check_skip: bool = False,
    ) -> None:
        from app.outputs.contracts import NumberNotice

        if number in self.used or (check_skip and number != self.next_number):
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
