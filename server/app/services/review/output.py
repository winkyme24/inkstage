import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.user_text import UserText
from app.services.scene_context_data import ContextReference

from .limits import MAX_FINDINGS, MAX_REFS, STORED_FACTOR, Kind, Lengths, Severity
from .quotes import Location, Paragraph, locate, normalize, utf16_units

type Outcome = Literal["findings", "clean", "unusable"]


class ModelShape(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class TextRef(ModelShape):
    ref: Literal["T"]
    quote: UserText = Field(min_length=1)
    paragraph: int = Field(ge=1)


class MaterialRef(ModelShape):
    ref: str = Field(min_length=1)
    quote: UserText = Field(min_length=1)


class Finding(ModelShape):
    paragraph: int = Field(ge=1)
    quote: UserText
    kind: Kind
    severity: Severity
    note: UserText
    basis: UserText
    refs: list[object] = Field(max_length=MAX_REFS)


def object_schema(properties: dict[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def output_schema() -> dict[str, object]:
    # Provider schema subsets vary. Enforce limits when checking the answer.
    paragraph = {"type": "integer"}
    quote = {"type": "string"}
    refs = [
        object_schema(
            {
                "ref": {"type": "string", "enum": ["T"]},
                "quote": quote,
                "paragraph": paragraph,
            }
        ),
        object_schema({"ref": {"type": "string"}, "quote": quote}),
    ]
    properties = {
        "paragraph": paragraph,
        "quote": quote,
        "kind": {"type": "string", "enum": list(get_args(Kind.__value__))},
        "severity": {"type": "string", "enum": list(get_args(Severity.__value__))},
        "note": {"type": "string"},
        "basis": {"type": "string"},
        "refs": {"type": "array", "items": {"anyOf": refs}},
    }
    return object_schema(
        {"findings": {"type": "array", "items": object_schema(properties)}}
    )


@dataclass(frozen=True)
class KeptFinding:
    location: Location
    kind: Kind
    severity: Severity
    quote: str = field(repr=False)
    note: str = field(repr=False)
    basis: str = field(repr=False)
    refs: list[dict[str, object]] = field(repr=False)
    utf16_start: int
    utf16_end: int


@dataclass(frozen=True)
class CheckedOutput:
    outcome: Outcome
    returned: int = 0
    dropped: dict[str, int] = field(default_factory=dict)
    findings: list[KeptFinding] = field(default_factory=list, repr=False)
    corrected: int = 0
    located: int = 0
    parseable: bool = False

    def counts(self) -> dict[str, object]:
        return {
            "returned": self.returned,
            "kept": len(self.findings),
            "dropped": self.dropped,
            "corrected": self.corrected,
            "located": self.located,
            "parseable": self.parseable,
            "ignored": 0,
            "fixed": 0,
        }


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field")
        result[key] = value
    return result


def reject_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant")


def parse_ref(raw: object, limits: Lengths) -> TextRef | MaterialRef | None:
    if not isinstance(raw, dict):
        return None
    model: type[TextRef | MaterialRef] = (
        TextRef if raw.get("ref") == "T" else MaterialRef
    )
    try:
        ref = model.model_validate(raw)
    except (ValidationError, UnicodeError):
        return None
    if len(ref.quote) > limits.quote * STORED_FACTOR:
        return None
    return ref


def parse_finding(raw: object, limits: Lengths) -> Finding | None:
    try:
        finding = Finding.model_validate(raw)
    except (ValidationError, UnicodeError):
        return None
    if (
        not finding.note.strip()
        or not finding.basis.strip()
        or len(finding.note) > limits.note * STORED_FACTOR
        or len(finding.basis) > limits.basis * STORED_FACTOR
        or len(finding.quote) > limits.quote * STORED_FACTOR
        or len(normalize(finding.quote).text) < limits.minimum_quote
    ):
        return None
    return finding


def material_quote(words: str, material: list[str]) -> str | None:
    if words:
        for source in material:
            norm = normalize(source)
            start = norm.text.find(words)
            if start >= 0:
                return source[norm.starts[start] : norm.ends[start + len(words) - 1]]
    return None


@dataclass(frozen=True)
class ReviewMaterial:
    text: str = field(repr=False)
    lines: list[Paragraph] = field(repr=False)
    limits: Lengths
    references: dict[str, ContextReference]
    excerpts: dict[str, list[str]] = field(repr=False)

    def resolve(
        self, ref: TextRef | MaterialRef, own: Location
    ) -> dict[str, object] | None:
        target = self.references.get(ref.ref)
        if target is None:
            return None
        words = normalize(ref.quote).text
        result: dict[str, object] = {"ref": ref.ref, **target.model_dump(mode="json")}
        if isinstance(ref, TextRef):
            match = locate(self.lines, words, ref.paragraph, self.limits.minimum_quote)
            if match is None or (match.start, match.end) == (own.start, own.end):
                return None
            original = self.text[match.start : match.end]
            if len(original) > self.limits.quote * STORED_FACTOR:
                return None
            return {
                **result,
                "paragraph": match.paragraph,
                "quote": original,
            }
        excerpt = material_quote(words, self.excerpts.get(ref.ref, []))
        if excerpt is None or len(excerpt) > self.limits.quote * STORED_FACTOR:
            return None
        return {**result, "quote": excerpt}


def check_output(
    raw: str, material: ReviewMaterial, *, complete: bool
) -> CheckedOutput:
    if not complete:
        return CheckedOutput("unusable")
    try:
        obj = json.loads(
            raw, object_pairs_hook=unique_object, parse_constant=reject_constant
        )
    except (ValueError, RecursionError):
        return CheckedOutput("unusable")
    if not isinstance(obj, dict) or set(obj) != {"findings"}:
        return CheckedOutput("unusable")
    entries = obj["findings"]
    if not isinstance(entries, list):
        return CheckedOutput("unusable")
    if not entries:
        return CheckedOutput("clean", parseable=True)
    counts: Counter[str] = Counter()
    kept: list[KeptFinding] = []
    seen: set[tuple[int, int, Kind]] = set()
    corrected = 0
    located = 0
    for entry in entries:
        finding = parse_finding(entry, material.limits)
        if finding is None:
            counts["invalid_shape"] += 1
            continue
        match = locate(
            material.lines,
            normalize(finding.quote).text,
            finding.paragraph,
            material.limits.minimum_quote,
        )
        if match is None:
            counts["quote_not_found"] += 1
            continue
        original = material.text[match.start : match.end]
        if len(original) > material.limits.quote * STORED_FACTOR:
            counts["quote_too_long"] += 1
            continue
        located += 1
        corrected += match.paragraph != finding.paragraph
        refs = [
            result
            for raw_ref in finding.refs
            if (parsed_ref := parse_ref(raw_ref, material.limits)) is not None
            and (result := material.resolve(parsed_ref, match)) is not None
        ]
        if finding.kind == "contradiction" and not refs:
            counts["basis_not_found"] += 1
            continue
        key = (match.start, match.end, finding.kind)
        if key in seen:
            counts["duplicate"] += 1
            continue
        seen.add(key)
        if len(kept) == MAX_FINDINGS:
            counts["over_limit"] += 1
            continue
        kept.append(
            KeptFinding(
                match,
                finding.kind,
                finding.severity,
                original,
                finding.note,
                finding.basis,
                refs,
                utf16_units(material.text[: match.start]),
                utf16_units(material.text[: match.end]),
            )
        )
    return CheckedOutput(
        "findings" if kept else "unusable",
        len(entries),
        dict(counts),
        kept,
        corrected,
        located,
        True,
    )
