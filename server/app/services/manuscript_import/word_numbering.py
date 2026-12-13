import re
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from app.core.errors import AppError

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def attribute(element: Element | None, name: str) -> str | None:
    return element.get(W + name) if element is not None else None


def value(element: Element | None, name: str) -> str | None:
    return attribute(element.find(W + name), "val") if element is not None else None


def integer(raw: str | None, default: int) -> int:
    if raw is not None and re.fullmatch(r"-?[0-9]{1,9}", raw):
        return int(raw)
    return default


def chinese(number: int) -> str | None:
    if not 0 <= number < 100_000_000:
        return None
    digits = "零一二三四五六七八九"
    if not number:
        return digits[0]

    def group(value: int) -> str:
        result = ""
        zero = False
        for index, unit in reversed(list(enumerate(("", "十", "百", "千")))):
            digit = value // (10**index) % 10
            if digit:
                if zero:
                    result += digits[0]
                result += digits[digit] + unit
                zero = False
            elif result:
                zero = True
        return result

    high, low = divmod(number, 10_000)
    result = group(low)
    if high:
        result = group(high) + "万" + (digits[0] if 0 < low < 1000 else "") + result
    return result.removeprefix("一") if result.startswith("一十") else result


def render_counter(number: int, format: str) -> str | None:
    if format in {"decimal", "decimalZero"}:
        return str(number).zfill(2 if format == "decimalZero" else 0)
    if format in {"chineseCounting", "chineseCountingThousand", "ideographTraditional"}:
        return chinese(number)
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


def level(element: Element) -> Level:
    suffix = {"tab": "\t", "space": " ", "nothing": ""}
    pattern = value(element, "lvlText") or ""
    if len(pattern) > 255:
        raise AppError("import.word_limits", 422)
    return Level(
        integer(value(element, "start"), 1),
        value(element, "numFmt") or "decimal",
        pattern,
        suffix.get(value(element, "suff") or "tab", "\t"),
    )


class WordNumbers:
    def __init__(self, root: Element | None) -> None:
        self.definitions: dict[str, dict[int, Level]] = {}
        self.counters: dict[str, dict[int, int]] = {}
        if root is None:
            return
        abstract: dict[str, dict[int, Level]] = {}
        for element in root.findall(W + "abstractNum"):
            identifier = attribute(element, "abstractNumId")
            if identifier is not None:
                abstract[identifier] = {
                    index: level(child)
                    for child in element.findall(W + "lvl")
                    if 0 <= (index := integer(attribute(child, "ilvl"), -1)) < 9
                }
        for element in root.findall(W + "num"):
            identifier = attribute(element, "numId")
            if identifier is None:
                continue
            levels = abstract.get(value(element, "abstractNumId") or "", {}).copy()
            for override in element.findall(W + "lvlOverride"):
                index = integer(attribute(override, "ilvl"), -1)
                if not 0 <= index < 9:
                    continue
                replacement = override.find(W + "lvl")
                if replacement is not None:
                    levels[index] = level(replacement)
                if (existing := levels.get(index)) and (
                    start := value(override, "startOverride")
                ):
                    levels[index] = Level(
                        integer(start, existing.start),
                        existing.format,
                        existing.pattern,
                        existing.suffix,
                    )
            self.definitions[identifier] = levels

    def take(self, identifier: str, index: int) -> str | None:
        levels = self.definitions.get(identifier, {})
        current = levels.get(index)
        if current is None:
            return None
        counters = self.counters.setdefault(identifier, {})
        for deeper in list(counters):
            if deeper > index:
                del counters[deeper]
        counters[index] = counters.get(index, current.start - 1) + 1
        unknown = False

        def replace(match: re.Match[str]) -> str:
            nonlocal unknown
            reference = int(match[1]) - 1
            definition = levels.get(reference)
            if definition is not None:
                number = counters.get(reference, definition.start)
                rendered = render_counter(number, definition.format)
                if rendered is not None:
                    return rendered
            unknown = True
            return ""

        if current.format == "bullet":
            return current.pattern + current.suffix
        if render_counter(counters[index], current.format) is None:
            return None
        result = re.sub(r"%([1-9])", replace, current.pattern)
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
        if self.default_run is not None:
            formatting.append(self.default_run)
        return outline, contents, number if number != "0" else None, index, formatting
