import re
from dataclasses import dataclass, replace
from xml.etree.ElementTree import Element

from app.core.app_error import AppError

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def attribute(element: Element | None, name: str) -> str | None:
    return element.get(W + name) if element is not None else None


def value(element: Element | None, name: str) -> str | None:
    return attribute(element.find(W + name), "val") if element is not None else None


def integer(raw: str | None, default: int) -> int:
    if raw is not None and re.fullmatch(r"-?[0-9]{1,9}", raw):
        return int(raw)
    return default


def chinese(number: int, *, japanese: bool = False) -> str | None:
    if not 0 <= number < 100_000_000:
        return None
    digits = "零一二三四五六七八九"
    if not number:
        return "〇" if japanese else digits[0]

    def group(value: int) -> str:
        result = ""
        zero = False
        for index, unit in reversed(list(enumerate(("", "十", "百", "千")))):
            digit = value // (10**index) % 10
            if digit:
                if zero and not japanese:
                    result += digits[0]
                result += (
                    "" if japanese and digit == 1 and index else digits[digit]
                ) + unit
                zero = False
            elif result:
                zero = True
        return result

    high, low = divmod(number, 10_000)
    result = group(low)
    if high:
        result = (
            group(high)
            + "万"
            + (digits[0] if not japanese and 0 < low < 1000 else "")
            + result
        )
    return result.removeprefix("一") if result.startswith("一十") else result


def render_counter(number: int, format: str) -> str | None:
    if format in {"decimal", "decimalZero"}:
        return str(number).zfill(2 if format == "decimalZero" else 0)
    if format in {"chineseCounting", "chineseCountingThousand", "japaneseCounting"}:
        return chinese(number, japanese=format == "japaneseCounting")
    if format == "ideographTraditional" and 1 <= number <= 10:
        return "甲乙丙丁戊己庚辛壬癸"[number - 1]
    if format in {"upperLetter", "lowerLetter"} and 1 <= number <= 2600:
        letter = chr(ord("A" if format == "upperLetter" else "a") + (number - 1) % 26)
        return letter * ((number - 1) // 26 + 1)
    return None


@dataclass(frozen=True)
class Level:
    start: int
    format: str
    pattern: str
    suffix: str
    restart_after: int | None
    legal: bool
    font: str | None


SYMBOLS = {
    "symbol": {
        0xB7: "•",
        0x61: "α",
        0x62: "β",
        0x67: "γ",
        0xB0: "°",
        0xB1: "±",
        0xA5: "∞",
    },
    "wingdings": {0x6C: "●", 0x6E: "■", 0xFC: "✓", 0xFB: "✗"},
    "wingdings 2": {0x50: "✓", 0x4F: "✗"},
}


def symbol(font: str | None, code: int) -> str | None:
    if 0xF000 <= code <= 0xF0FF:
        code -= 0xF000
    return SYMBOLS.get((font or "").strip().casefold(), {}).get(code)


def level(element: Element, index: int) -> Level:
    suffix = {"tab": "\t", "space": " ", "nothing": ""}
    pattern = value(element, "lvlText") or ""
    if len(pattern) > 255:
        raise AppError("import.word_limits", 422)
    restart = integer(value(element, "lvlRestart"), index)
    if not 0 <= restart <= index:
        restart = index
    legal = element.find(W + "isLgl")
    fonts = element.find(f"{W}rPr/{W}rFonts")
    return Level(
        integer(value(element, "start"), 0),
        value(element, "numFmt") or "decimal",
        pattern,
        suffix.get(value(element, "suff") or "tab", "\t"),
        restart - 1 if restart else None,
        legal is not None and attribute(legal, "val") not in {"0", "false", "off"},
        attribute(fonts, "ascii") or attribute(fonts, "hAnsi"),
    )


class WordNumbers:
    def __init__(self, root: Element | None) -> None:
        self.definitions: dict[str, tuple[str, dict[int, Level], set[int]]] = {}
        self.counters: dict[str, dict[tuple[str | None, int], tuple[int, Level]]] = {}
        if root is None:
            return
        abstract: dict[str, dict[int, Level]] = {}
        for element in root.findall(W + "abstractNum"):
            identifier = attribute(element, "abstractNumId")
            if identifier is not None:
                abstract[identifier] = {
                    index: level(child, index)
                    for child in element.findall(W + "lvl")
                    if 0 <= (index := integer(attribute(child, "ilvl"), -1)) < 9
                }
        for element in root.findall(W + "num"):
            identifier = attribute(element, "numId")
            if identifier is None:
                continue
            abstract_id = value(element, "abstractNumId") or ""
            levels = abstract.get(abstract_id, {}).copy()
            independent: set[int] = set()
            for override in element.findall(W + "lvlOverride"):
                index = integer(attribute(override, "ilvl"), -1)
                if not 0 <= index < 9:
                    continue
                replacement = override.find(W + "lvl")
                if replacement is not None:
                    changed = level(replacement, index)
                    original = levels.get(index)
                    if original is not None:
                        changed = replace(
                            changed,
                            start=original.start,
                            restart_after=original.restart_after,
                        )
                    levels[index] = changed
                if (existing := levels.get(index)) and (
                    start := value(override, "startOverride")
                ):
                    levels[index] = replace(
                        existing, start=integer(start, existing.start)
                    )
                    independent.add(index)
            self.definitions[identifier] = abstract_id, levels, independent

    def take(self, identifier: str, index: int) -> str | None:
        definition = self.definitions.get(identifier)
        if definition is None:
            return None
        abstract_id, levels, independent = definition
        current = levels.get(index)
        if current is None:
            return None

        def key(level_index: int) -> tuple[str | None, int]:
            return (identifier if level_index in independent else None, level_index)

        counters = self.counters.setdefault(abstract_id, {})
        for previous, (_, prior_level) in list(counters.items()):
            # Word also restarts for a level above the specified trigger.
            if (
                prior_level.restart_after is not None
                and index <= prior_level.restart_after
            ):
                del counters[previous]
        current_key = key(index)
        prior = (
            counters[current_key][0] if current_key in counters else current.start - 1
        )
        counters[current_key] = prior + 1, current
        if current.format == "none":
            return ""
        unknown = False

        def substitute(match: re.Match[str]) -> str:
            nonlocal unknown
            reference = int(match[1]) - 1
            if reference > index:
                return ""
            referenced = levels.get(reference)
            if referenced is not None:
                reference_key = key(reference)
                number = (
                    counters[reference_key][0]
                    if reference_key in counters
                    else referenced.start
                )
                rendered = render_counter(
                    number, "decimal" if current.legal else referenced.format
                )
                if rendered is not None:
                    return rendered
            unknown = True
            return ""

        if current.format == "bullet":
            if len(current.pattern) != 1:
                return None
            code = ord(current.pattern)
            if (
                0xE000 <= code <= 0xF8FF
                or current.font
                and current.font.casefold() in SYMBOLS
            ):
                glyph = symbol(current.font, code)
            else:
                glyph = current.pattern
            return glyph + current.suffix if glyph else None
        if (
            render_counter(prior + 1, "decimal" if current.legal else current.format)
            is None
        ):
            return None
        result = re.sub(r"%([1-9])", substitute, current.pattern)
        return None if unknown else result + current.suffix


class WordStyles:
    def __init__(self, root: Element | None) -> None:
        self.by_id = (
            {
                key: element
                for element in root.findall(W + "style")
                if (key := attribute(element, "styleId")) is not None
            }
            if root is not None
            else {}
        )
        self.default_paragraph = next(
            (
                key
                for key, style in self.by_id.items()
                if attribute(style, "type") == "paragraph"
                and attribute(style, "default") in {"1", "true", "on"}
            ),
            None,
        )
        self.default_run = (
            root.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr")
            if root is not None
            else None
        )

    def ancestry(self, identifier: str | None) -> list[Element]:
        styles: list[Element] = []
        seen: set[str] = set()
        while identifier in self.by_id and identifier not in seen:
            if len(styles) >= 96:
                raise AppError("import.word_limits", 422)
            seen.add(identifier)
            style = self.by_id[identifier]
            styles.append(style)
            identifier = value(style, "basedOn")
        return styles

    def paragraph(
        self, properties: Element | None
    ) -> tuple[int | None, bool, str | None, int, list[Element]]:
        identifier = value(properties, "pStyle") or self.default_paragraph
        styles = self.ancestry(identifier)
        labels = {identifier or "", *(value(style, "name") or "" for style in styles)}
        contents = any(
            re.match(r"(toc|table of contents)", label, re.I) for label in labels
        )
        outline = None
        number = None
        index = 0
        for parent in [properties, *(style.find(W + "pPr") for style in styles)]:
            if parent is None:
                continue
            if outline is None and (raw := value(parent, "outlineLvl")) is not None:
                depth = integer(raw, 9)
                if 0 <= depth < 9:
                    outline = depth
            numbering = parent.find(W + "numPr")
            if number is None and (raw := value(numbering, "numId")) is not None:
                number = raw
                index = integer(value(numbering, "ilvl"), 0)
        if outline is None:
            built_in = re.fullmatch(r"heading\s*([1-9])", identifier or "", re.I)
            if built_in:
                outline = int(built_in[1]) - 1
        formatting = [
            style_properties
            for style in styles
            if (style_properties := style.find(W + "rPr")) is not None
        ]
        return outline, contents, number if number != "0" else None, index, formatting
