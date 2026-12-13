import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

type ScreenplayLineKind = Literal["scene", "action", "speech", "transition", "cast"]

COLON = re.compile(r"[:：]")
PARENTHESES = r"(?:（([^（）]*)）|\(([^()]*)\))"
ASIDE = re.compile(PARENTHESES)
SPEAKER_ASIDE = re.compile(PARENTHESES + r"\s*[:：]")
LINES = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$")
SIGN = re.compile(
    r"^(?:墙上|门上|牌上|纸上|屏幕上|告示上|信上).*(?:写着|写道|贴着|印着|刻着|显示)$"
)
CALLOUT = re.compile(r"(?:有人喊|有人叫|喊道|叫道|说道|传来)$")
SCENE_LABEL = re.compile(r"^场景\s*[:：]\s*")
SCENE_NUMBER = re.compile(
    r"^(?:第[零〇一二两三四五六七八九十百千0-9]+场[：:\s]*"
    r"|\d+[.．、:：](?!\d)\s*)"
)
BARE_SCENE_NUMBER = re.compile(r"^\d+\s+")
SCENE_HINT = re.compile(r"^(?:场景(?=\s|$)|第[^：:\s]{1,8}场(?=[：:\s]|$)|[内外]景)")
SIDE_FIRST = re.compile(r"^(内|外)景(?:[：:\s]+|$)")
TIME = r"清晨|早晨|白天|日间|夜间|午夜|傍晚|黄昏|黎明|凌晨|上午|下午|日|夜|晨|昼|晚"
SCENE_FIELDS = re.compile(rf"^(.+?)\s+({TIME})\s+(内|外|内景|外景)$")
PLACE_TIME = re.compile(rf"^(.+?)\s+({TIME})$")
CAST_LABEL = re.compile(r"^人物\s*[:：]")
DIRECTION_LABELS = {"时间", "地点"}
VOICE_OVER = re.compile(
    r"画外音|旁白|内心独白|(?<![a-z])(?:v\.?o\.?|o\.?s\.?)(?![a-z])",
    re.IGNORECASE | re.ASCII,
)
SPEECH_LABELS = {"旁白", "字幕", "画外音", "内心独白", "众人", "群众"}


@dataclass(frozen=True)
class ScreenplayLine:
    kind: ScreenplayLineKind
    raw: str = field(repr=False)
    speaker: str | None = field(default=None, repr=False)
    aside: str | None = field(default=None, repr=False)
    words: str | None = field(default=None, repr=False)
    heading: str | None = field(default=None, repr=False)
    cast_name: str | None = field(default=None, repr=False)
    voice_over: bool = False


@dataclass(frozen=True)
class ScreenplayReading:
    lines: tuple[ScreenplayLine, ...] = field(repr=False)
    doubtful_lines: tuple[int, ...]


def scene_heading(line: str) -> tuple[bool, str | None]:
    label = SCENE_LABEL.match(line)
    content = line[label.end() :] if label else line
    number = SCENE_NUMBER.match(content)
    prefix = number or BARE_SCENE_NUMBER.match(content)
    description = content[prefix.end() :] if prefix else content
    fields = SCENE_FIELDS.fullmatch(description.rstrip())
    if fields and (label or prefix):
        place, time, side = fields.groups()
        return True, f"{place}　{time}　{side[0]}"
    side_first = SIDE_FIRST.match(description)
    if side_first:
        fields = PLACE_TIME.fullmatch(description[side_first.end() :].rstrip())
        if fields:
            place, time = fields.groups()
            return True, f"{place}　{time}　{side_first[1]}"
    heading = description if number else content
    if label and heading.strip():
        return True, heading
    return bool(label or number or side_first or SCENE_HINT.match(line)), None


def read_screenplay(text: str, people: Iterable[str] = ()) -> ScreenplayReading:
    cast = (
        dict(people) if isinstance(people, Mapping) else {name: name for name in people}
    )
    known = set(cast)
    lines: list[ScreenplayLine] = []
    doubtful = []
    for number, physical_line in enumerate(LINES.finditer(text), start=1):
        raw = physical_line[0]
        line = raw.rstrip("\r\n").lstrip()
        scene, heading = scene_heading(line)
        if scene:
            if heading is None:
                doubtful.append(number)
                lines.append(ScreenplayLine("action", raw))
            else:
                lines.append(ScreenplayLine("scene", raw, heading=heading))
        elif CAST_LABEL.match(line):
            lines.append(ScreenplayLine("cast", raw))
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
            if name in DIRECTION_LABELS:
                lines.append(ScreenplayLine("transition", raw))
                continue
            voice_label = VOICE_OVER.fullmatch(name) is not None
            label = voice_label or name in SPEECH_LABELS
            if CALLOUT.search(name):
                doubtful.append(number)
                lines.append(ScreenplayLine("action", raw))
                continue
            if name not in known and not label:
                doubtful.append(number)
            short_name = (
                1 <= len(name) <= 6
                and not any(unicodedata.category(char).startswith("P") for char in name)
                and SIGN.fullmatch(name) is None
            )
            if name not in known and not label and not short_name:
                lines.append(ScreenplayLine("action", raw))
                continue
            if aside is None and (match := ASIDE.match(words.lstrip(" \t"))):
                aside = next(group for group in match.groups() if group is not None)
                words = words.lstrip(" \t")[match.end() :]
            known.add(name)
            lines.append(
                ScreenplayLine(
                    "speech",
                    raw,
                    name,
                    aside,
                    words,
                    cast_name=None if label else cast.get(name, name),
                    voice_over=voice_label
                    or VOICE_OVER.search(aside or "") is not None,
                )
            )
    return ScreenplayReading(tuple(lines), tuple(doubtful))
