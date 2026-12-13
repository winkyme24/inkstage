import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ai.types import Tier
from app.core.errors import AppError
from app.core.user_text import UserText
from app.services.assist.arrange import ArrangeOutput, Ordering
from app.services.outline_data import Body, BulkNode, Purpose, State, Title

type AnchorKind = Literal["outline", "node", "span", "scene"]
# Stored runs outlive their tools. Keep codes here even if a tool is retired.
type ToolCode = Literal[
    "arrange",
    "import_outline",
    "free_question",
    "bridge",
    "justify",
    "ground_emotion",
    "enrich_cast",
    "stress_test",
    "flesh_out",
    "scene_approaches",
    "scene_write",
    "scene_revise",
    "scene_continue",
    "screenplay_adapt",
]
type ItemKind = Literal[
    "answer", "option", "proposal", "finding", "question", "verdict"
]
type OptionFlavour = Literal["expected", "surprise"]
type FindingCheck = Literal[
    "logic", "motive", "knowledge", "setting", "providence", "thread", "earned"
]
type FindingSeverity = Literal["hard", "soft", "minor"]
type CauseKind = Literal[
    "outside_constraint",
    "own_choice",
    "false_belief",
    "changed_identity",
    "duty",
    "other",
]
type FigureKind = Literal["character", "faction"]
type FigureScale = Literal["one_arc", "recurring"]
type ExplanatoryText = Annotated[UserText, Field(min_length=1, max_length=4000)]
type ShortNote = Annotated[UserText, Field(max_length=2000)]
type FigureText = Annotated[UserText, Field(min_length=1, max_length=2000)]
NODE_BEAT_TOOLS = frozenset({"justify", "ground_emotion", "flesh_out"})


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FreeQuestion(Fields):
    question: Annotated[UserText, Field(min_length=1, max_length=4000)]
    want_options: bool = False


class ImportOutline(Fields):
    text: Annotated[UserText, Field(min_length=1, max_length=30000)]


class BeatNote(Fields):
    note: ShortNote | None = None


class Justify(Fields):
    need: Annotated[UserText, Field(min_length=1, max_length=2000)]
    purpose: ShortNote | None = None


class ImportMarker(Fields):
    level: Annotated[int, Field(strict=True, ge=1, le=4)]
    title: Title
    starts_with: Annotated[UserText, Field(min_length=10, max_length=40)]
    state: State


class ImportMarkers(Fields):
    markers: list[ImportMarker] = Field(min_length=1)


class ImportedOutline(Fields):
    nodes: list[BulkNode]


class Answer(Fields):
    text: ExplanatoryText


class ProposedNode(Fields):
    title: Title
    body: Body | None
    purpose: Purpose | None
    state: State
    entity_names: list[Title]


class Option(Fields):
    title: Title
    flavour: OptionFlavour
    nodes: Sequence[ProposedNode] = Field(min_length=1, max_length=30)
    holds_because: ExplanatoryText
    draws_on: list[ExplanatoryText]
    does: list[ExplanatoryText]
    sets_up: list[ExplanatoryText]
    costs: ExplanatoryText
    conflicts_with: list[ExplanatoryText]


class FleshOutOption(Option):
    nodes: Sequence[ProposedNode] = Field(min_length=3, max_length=7)


class OutlineFinding(Fields):
    check: FindingCheck
    severity: FindingSeverity
    problem: Annotated[UserText, Field(min_length=1, max_length=2000)]
    suggestion: ShortNote | None = None
    node_ids: list[UserText] = Field(min_length=1, max_length=2)


class JustifyOption(Option):
    why_it_happens: ExplanatoryText
    why_it_lasts: ExplanatoryText
    cause_kind: CauseKind


class FigureTie(Fields):
    name: Title
    how: FigureText


class Figure(Option):
    name: Title
    kind: FigureKind
    who: FigureText
    wants: FigureText
    own_logic: FigureText
    methods: FigureText
    line: FigureText
    not_a_mask: FigureText
    ties: Sequence[FigureTie]
    enters_at: ShortNote | None
    scale: FigureScale
    nodes: Sequence[ProposedNode] = Field(min_length=2, max_length=4)
    holds_because: FigureText
    draws_on: list[FigureText]
    does: list[FigureText]
    sets_up: list[FigureText]
    costs: FigureText
    conflicts_with: list[FigureText]

    @field_validator("nodes")
    @classmethod
    def limit_node_text(cls, nodes: Sequence[ProposedNode]) -> Sequence[ProposedNode]:
        if any(node.body is not None and len(node.body) > 2000 for node in nodes):
            raise ValueError("Figure node bodies must have at most 2000 characters")
        return nodes


class GapReading(Answer):
    text: FigureText


class AnswerItem(Fields):
    kind: Literal["answer"]
    content: Answer


class OptionItem(Fields):
    kind: Literal["option"]
    content: Option


class FreeQuestionOutput(Fields):
    items: list[AnswerItem | OptionItem]


class OptionsOutput(Fields):
    items: list[OptionItem]


class FleshOutItem(OptionItem):
    content: FleshOutOption


class FleshOutOutput(Fields):
    items: list[FleshOutItem]


class OutlineFindingItem(Fields):
    kind: Literal["finding"]
    content: OutlineFinding


class StressTestOutput(Fields):
    items: list[OutlineFindingItem]


class JustifyItem(OptionItem):
    content: JustifyOption


class JustifyOutput(Fields):
    items: list[JustifyItem]


class GapItem(AnswerItem):
    content: GapReading


class FigureItem(OptionItem):
    content: Figure


class EnrichCastOutput(Fields):
    items: list[GapItem | FigureItem]


@dataclass(frozen=True)
class ItemSpec:
    model: type[BaseModel]
    expected: range | None = None
    enabled_by: str | None = None
    keep_at_most: int | None = None

    def enabled(self, inputs: Mapping[str, object]) -> bool:
        return self.enabled_by is None or inputs.get(self.enabled_by) is True


@dataclass(frozen=True)
class Tool:
    anchors: frozenset[AnchorKind]
    input_model: type[BaseModel]
    items: dict[str, ItemSpec]
    output_model: type[BaseModel]
    role: str
    tier: Tier
    prompt_file: str
    max_tokens: int
    rules: Literal["all"] | frozenset[str]
    requires_surprise: bool = False
    roster: bool = False
    shared_options: bool = True


TOOLS = {
    "arrange": Tool(
        frozenset({"outline"}),
        BeatNote,
        {"option": ItemSpec(Ordering, expected=range(1, 4))},
        ArrangeOutput,
        "assist",
        "strong",
        "arrange.md",
        12000,
        "all",
        shared_options=False,
    ),
    "import_outline": Tool(
        frozenset({"outline", "span"}),
        ImportOutline,
        {},
        ImportMarkers,
        "assist",
        "fast",
        "import_outline.md",
        8000,
        "all",
    ),
    "free_question": Tool(
        frozenset({"outline", "node", "span"}),
        FreeQuestion,
        {
            "answer": ItemSpec(Answer, expected=range(1, 2), keep_at_most=1),
            "option": ItemSpec(Option, expected=range(3, 6), enabled_by="want_options"),
        },
        FreeQuestionOutput,
        "assist",
        "strong",
        "free_question.md",
        12000,
        "all",
    ),
    "bridge": Tool(
        frozenset({"span"}),
        BeatNote,
        {"option": ItemSpec(Option, expected=range(3, 6))},
        OptionsOutput,
        "assist",
        "strong",
        "bridge.md",
        12000,
        "all",
        requires_surprise=True,
    ),
    "justify": Tool(
        frozenset({"node"}),
        Justify,
        {"option": ItemSpec(JustifyOption, expected=range(3, 6))},
        JustifyOutput,
        "assist",
        "strong",
        "justify.md",
        12000,
        "all",
        requires_surprise=True,
    ),
    "ground_emotion": Tool(
        frozenset({"node"}),
        BeatNote,
        {"option": ItemSpec(Option, expected=range(3, 6))},
        OptionsOutput,
        "assist",
        "strong",
        "ground_emotion.md",
        10000,
        "all",
        requires_surprise=True,
    ),
    "enrich_cast": Tool(
        frozenset({"span", "outline"}),
        BeatNote,
        {
            "answer": ItemSpec(GapReading, expected=range(1, 2), keep_at_most=1),
            "option": ItemSpec(Figure, expected=range(3, 6), keep_at_most=5),
        },
        EnrichCastOutput,
        "assist",
        "strong",
        "enrich_cast.md",
        16000,
        "all",
        requires_surprise=True,
        roster=True,
    ),
    "stress_test": Tool(
        frozenset({"span", "outline"}),
        BeatNote,
        {"finding": ItemSpec(OutlineFinding, keep_at_most=12)},
        StressTestOutput,
        "review.logic",
        "strong",
        "stress_test.md",
        10000,
        "all",
    ),
    "flesh_out": Tool(
        frozenset({"node"}),
        BeatNote,
        {"option": ItemSpec(FleshOutOption, expected=range(2, 4))},
        FleshOutOutput,
        "assist",
        "strong",
        "flesh_out.md",
        12000,
        "all",
        requires_surprise=True,
    ),
}
PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
ITEM_STATES = {
    "answer": {"open", "dismissed"},
    "option": {"open", "picked", "dismissed"},
    "proposal": {"open", "picked", "dismissed"},
    "finding": {"open", "ignored", "fixed"},
    "question": {"open", "answered"},
    "verdict": {"open"},
}


def read_prompt(filename: str) -> tuple[str, str]:
    header, _, body = (PROMPTS / filename).read_text(encoding="utf-8").partition("\n")
    name, separator, version = header.partition(": ")
    if separator != ": " or name != "version" or not version or not body.strip():
        raise ValueError("Invalid assist prompt version header")
    return version, body.strip()


def prompt(
    tool_code: str, tool: Tool, inputs: Mapping[str, object]
) -> tuple[dict[str, str], str]:
    files = {"_frame": "_frame.md", tool_code: tool.prompt_file}
    option = tool.items.get("option")
    if tool.shared_options and option is not None and option.enabled(inputs):
        files["_options"] = "_options.md"
    if tool_code == "flesh_out":
        files[tool_code] = files.pop(tool_code)
    prompts = {key: read_prompt(filename) for key, filename in files.items()}
    return (
        {key: version for key, (version, _) in prompts.items()},
        "\n\n".join(body for _, body in prompts.values()),
    )


def json_items(text: str, key: str = "items") -> list[object]:
    decoder = json.JSONDecoder()
    for offset, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _ = decoder.raw_decode(text, offset)
        except (ValueError, RecursionError):
            continue
        if isinstance(value, dict):
            value = value.get(key)
        if isinstance(value, list):
            return value
        break
    raise AppError("assist.unparseable_output", 422)


def parse_items(
    tool: Tool, text: str, inputs: Mapping[str, object], *, node_map: object = None
) -> tuple[list[tuple[str, BaseModel]], bool]:
    items: list[tuple[str, BaseModel]] = []
    counts: Counter[str] = Counter()
    values = json_items(text)
    seen_findings: set[tuple[str, frozenset[str], str]] = set()
    duplicates = 0
    saw_finding = False
    partial = False
    for value in values:
        if not isinstance(value, dict) or set(value) != {"kind", "content"}:
            continue
        kind = value["kind"]
        if not isinstance(kind, str) or (spec := tool.items.get(kind)) is None:
            continue
        if not spec.enabled(inputs):
            continue
        try:
            content = spec.model.model_validate(value["content"])
        except ValidationError:
            continue
        if isinstance(content, OutlineFinding):
            assert isinstance(node_map, dict)
            saw_finding = True
            anchors = [
                identifier for identifier in content.node_ids if identifier in node_map
            ]
            partial |= len(anchors) != len(content.node_ids)
            if not anchors:
                continue
            key = (content.check, frozenset(anchors), content.problem.casefold())
            if key in seen_findings:
                duplicates += 1
                continue
            seen_findings.add(key)
            content.node_ids = list(dict.fromkeys(anchors))
        if spec.keep_at_most is not None and counts[kind] >= spec.keep_at_most:
            continue
        items.append((kind, content))
        counts[kind] += 1
    accepts_empty = (
        tool.output_model is ArrangeOutput
        or saw_finding
        or ("finding" in tool.items and not values)
    )
    if not items and not accepts_empty:
        raise AppError("assist.unparseable_output", 422)
    partial |= len(items) + duplicates != len(values) or any(
        spec.expected is not None
        and spec.enabled(inputs)
        and counts[kind] not in spec.expected
        for kind, spec in tool.items.items()
    )
    if tool.requires_surprise:
        surprises = sum(
            isinstance(content, Option) and content.flavour == "surprise"
            for _, content in items
        )
        partial |= surprises != 1
    kinds = [
        content.cause_kind
        for _, content in items
        if isinstance(content, JustifyOption) and content.cause_kind != "other"
    ]
    partial |= len(kinds) != len(set(kinds))
    return items, partial
