import json
import re
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.review.context import prompt
from app.services.review.limits import CJK, MAX_FINDINGS, MAX_REFS, OTHER, STORED_FACTOR
from app.services.review.output import ReviewMaterial, check_output, output_schema
from app.services.review.quotes import locate, normalize, paragraphs
from app.services.scene_context_data import ContextReference

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "server/tests/review_eval"


def test_prompts_match_architect_and_numeric_contract() -> None:
    task = (ROOT / "docs/tasks/110-review-logic.md").read_text(encoding="utf-8")
    frame, logic = re.findall(r"```text\n(.*?)\n```", task, re.S)[:2]
    assert prompt("_review_frame") == (1, frame)
    assert prompt("review_logic") == (1, logic)
    maximum = re.search(r"At most (\d+) findings", logic)
    assert maximum and int(maximum[1]) == MAX_FINDINGS
    assert ("at most " + {2: "two"}[MAX_REFS] + " entries") in logic
    schema = json.dumps(output_schema())
    for keyword in ("maxItems", "minLength", "maxLength", "minimum", "pattern"):
        assert f'"{keyword}"' not in schema
    assert f"{CJK.quote} characters; at least {CJK.minimum_quote}" in task
    assert f"{CJK.note} characters" in task and f"{CJK.basis} characters" in task
    assert f"({OTHER.quote}, {OTHER.note}, {OTHER.basis})" in task
    assert f"minimum quote is {OTHER.minimum_quote}" in task
    assert "Stored limits are twice" in task and STORED_FACTOR == 2


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("ＡＢＣ　Ａ\u00a0Ｂ\u200bＣ", "ABCABC"),
        ("“甲”『乙』«丙»‘丁’", '"甲""乙""丙""丁"'),
        ("甲—–―‐－~〜～-乙", "甲-乙"),
        ("甲｡乙。丙．丁", "甲.乙.丙.丁"),
        ("甲。。。乙……丙...丁⋯⋯戊", "甲…乙…丙…丁…戊"),
        ("甲·乙•丙・丁‧戊", "甲·乙·丙·丁·戊"),
        ("Ａa、臺台一１", "Aa、臺台一1"),
    ],
)
def test_normalization(source: str, expected: str) -> None:
    assert normalize(source).text == expected


def material(text: str, *, english: bool = False) -> ReviewMaterial:
    refs = {
        "C1": ContextReference(kind="card", id=uuid4(), revision=1),
        "T": ContextReference(kind="version", id=uuid4(), revision=2),
    }
    return ReviewMaterial(
        text,
        paragraphs(text),
        OTHER if english else CJK,
        refs,
        {"C1": ["左臂三年前齐肩而断。", "She sold the grey mare."]},
    )


def finding(**changes: object) -> dict[str, object]:
    return {
        "paragraph": 1,
        "quote": "双手抱起木箱",
        "kind": "cause",
        "severity": "soft",
        "note": "缺少交代",
        "basis": "正文缺少经过",
        "refs": [],
        **changes,
    }


def checked(text: str, *items: object, english: bool = False):
    return check_output(
        json.dumps({"findings": items}),
        material(text, english=english),
        complete=True,
    )


def test_repeated_quotes_use_paragraph_and_tie_break() -> None:
    lines = paragraphs("她抱起木箱。她抱起木箱。\n别的场面。\n她抱起木箱。")
    first = locate(lines, "她抱起木箱", 1, 4)
    exact = locate(lines, "她抱起木箱", 3, 4)
    tie = locate(lines, "她抱起木箱", 2, 4)
    assert first and (first.start, first.ambiguous) == (0, True)
    assert exact and (exact.paragraph, exact.ambiguous) == (3, False)
    assert tie and (tie.paragraph, tie.ambiguous) == (1, True)


def test_original_offsets_and_skipped_words() -> None:
    text = "先前一行。\r\n \r\n😀ＡＢ双手抱起木箱——迅速往外走"
    result = checked(text, finding(quote="AB双手...迅速往外"))
    (found,) = result.findings
    assert found.quote == "ＡＢ双手抱起木箱——迅速往外"
    assert text[found.location.start : found.location.end] == found.quote
    assert found.utf16_start == found.location.start + 1
    assert found.utf16_end == found.location.end + 1
    assert found.location.paragraph == 2
    assert result.corrected == 1
    assert checked("她双手抱起\n木箱重重落下", finding()).dropped == {
        "quote_not_found": 1
    }
    assert (
        locate(
            paragraphs("甲乙丙丁" + "一" * 200 + "戊己庚辛"), "甲乙丙丁…戊己庚辛", 1, 4
        )
        is None
    )


@pytest.mark.parametrize(
    ("text", "entry"),
    [
        (
            "他双手抱起木箱",
            finding(
                kind="contradiction",
                severity="hard",
                refs=[{"ref": "C1", "quote": "左臂三年前齐肩而断。"}],
            ),
        ),
        ("他双手抱起木箱", finding(kind="motive")),
        (
            "她要了两碗面\n三只空碗摞在桌角",
            finding(
                paragraph=2,
                quote="三只空碗摞在桌角",
                kind="contradiction",
                severity="minor",
                refs=[{"ref": "T", "paragraph": 1, "quote": "她要了两碗面"}],
            ),
        ),
    ],
)
def test_severities(text: str, entry: dict[str, object]) -> None:
    result = checked(text, entry)
    (found,) = result.findings
    assert found.severity == entry["severity"]


def test_storage_limits_validation_and_order() -> None:
    text = "He turned the wheel.\nShe sold the grey mare."
    quote = "He turned the wheel."
    answer = finding(quote=quote, note="x" * (OTHER.note * STORED_FACTOR))
    result = checked(
        text,
        finding(quote=quote, extra=True),
        finding(quote=quote, note="x" * (OTHER.note * STORED_FACTOR + 1)),
        finding(
            quote=quote, kind="contradiction", refs=[{"ref": "S1", "quote": quote}]
        ),
        finding(
            quote=quote,
            kind="contradiction",
            refs=[{"ref": "T", "paragraph": 1, "quote": quote}],
        ),
        answer,
        answer,
        finding(
            quote="She sold the grey mare.",
            kind="contradiction",
            refs=[
                {"ref": "C1", "quote": "She sold the grey mare."},
                {"ref": "R1", "quote": "discard this"},
            ],
        ),
        english=True,
    )
    assert result.dropped == {"invalid_shape": 2, "basis_not_found": 2, "duplicate": 1}
    assert result.findings[0].note == answer["note"]
    assert [ref["ref"] for ref in result.findings[1].refs] == ["C1"]


def test_ninth_valid_finding_is_dropped() -> None:
    quotes = [f"她双手抱起第{index}个木箱" for index in range(9)]
    result = checked("\n".join(quotes), *(finding(quote=quote) for quote in quotes))
    assert result.returned == 9 and len(result.findings) == MAX_FINDINGS
    assert result.dropped == {"over_limit": 1}


def test_overlong_located_span_is_quote_too_long() -> None:
    limit = CJK.quote * STORED_FACTOR
    exact_text = "甲乙丙丁" + "一" * (limit - 8) + "戊己庚辛"
    over_text = "甲乙丙丁" + "一" * (limit - 7) + "戊己庚辛"
    spaced_text = "甲乙丙丁" + " " * (limit - 6) + "戊己庚辛"
    assert len(exact_text) == limit
    assert len(over_text) == limit + 1
    assert len(spaced_text) == limit + 2
    assert len(checked(exact_text, finding(quote="甲乙丙丁…戊己庚辛")).findings) == 1
    over = checked(over_text, finding(quote="甲乙丙丁…戊己庚辛"))
    assert over.outcome == "unusable" and over.dropped == {"quote_too_long": 1}
    spaced = checked(spaced_text, finding(quote="甲乙丙丁戊己庚辛"))
    assert spaced.outcome == "unusable" and spaced.dropped == {"quote_too_long": 1}


def test_malformed_ref_drops_only_that_ref() -> None:
    text = "先前一行。\n他双手抱起木箱"
    over_ref_quote = "左" * (CJK.quote * STORED_FACTOR + 1)
    result = checked(
        text,
        finding(
            paragraph=2,
            kind="cause",
            refs=[{"ref": "T", "quote": "先前一行"}],
        ),
        finding(
            paragraph=2,
            kind="contradiction",
            refs=[
                {"ref": "T", "quote": "先前一行"},
                {"ref": "C1", "quote": "左臂三年前齐肩而断。"},
            ],
        ),
        finding(
            paragraph=2,
            kind="contradiction",
            refs=[{"ref": "T", "quote": "先前一行"}],
        ),
        finding(
            paragraph=2,
            kind="contradiction",
            refs=[
                "not-an-object",
                {"ref": "C1", "quote": over_ref_quote},
            ],
        ),
        finding(
            paragraph=2,
            kind="contradiction",
            refs=[{"ref": "C1", "quote": "左臂三年前齐肩而断。", "paragraph": 1}],
        ),
        finding(paragraph=2, kind="cause", refs="not-a-list"),
        finding(
            paragraph=2,
            kind="cause",
            refs=[
                {"ref": "C1", "quote": "左臂三年前齐肩而断。"},
                {"ref": "T", "quote": "先前一行"},
                {"ref": "C1", "quote": "左臂三年前齐肩而断。"},
            ],
        ),
    )
    assert len(result.findings) == 2
    assert result.findings[0].kind == "cause" and result.findings[0].refs == []
    assert result.findings[1].kind == "contradiction"
    assert [ref["ref"] for ref in result.findings[1].refs] == ["C1"]
    assert result.dropped == {"basis_not_found": 3, "invalid_shape": 2}


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        '{"findings": []}!',
        '{"findings": [],"extra":0}',
        '{"findings":[],"findings":[]}',
    ],
)
def test_invalid_output(raw: str) -> None:
    assert check_output(raw, material(""), complete=True).outcome == "unusable"


def test_result_outcomes() -> None:
    assert checked("").outcome == "clean"
    assert checked("", finding()).outcome == "unusable"
    assert (
        check_output('{"findings":[]}', material(""), complete=False).outcome
        == "unusable"
    )


@pytest.mark.parametrize(
    "case_path", sorted(CASES.glob("S*.json")), ids=lambda path: path.stem
)
def test_architect_cases_with_canned_output(case_path: Path) -> None:
    case = json.loads(case_path.read_text("utf-8"))
    text = "\n".join(case["paragraphs"])
    sample = material(text, english=case["language"] == "en")
    if case.get("card"):
        sample.excerpts["C1"] = case["card"]
    if case.get("earlier"):
        sample.excerpts["E1"] = [case["earlier"]]
        sample.references["E1"] = ContextReference(
            kind="version", id=uuid4(), revision=1
        )
    items = [
        finding(
            paragraph=paragraph, quote=quote, kind=kind, severity=severity, refs=refs
        )
        for paragraph, quote, kind, severity, refs in case["canned"]
    ]
    result = check_output(json.dumps({"findings": items}), sample, complete=True)
    assert result.outcome == ("findings" if items else "clean")
    assert len(result.findings) == len(items)
    for located, expected in zip(result.findings, items, strict=True):
        assert located.location.paragraph == expected["paragraph"]
        assert (
            located.kind == expected["kind"]
            and located.severity == expected["severity"]
        )
