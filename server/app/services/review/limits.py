from dataclasses import dataclass
from typing import Literal

type Kind = Literal["contradiction", "cause", "motive", "convenience"]
type Severity = Literal["hard", "soft", "minor"]
type ReviewFindingState = Literal["open", "ignored", "fixed"]

ACTION = "review"
ROLE = "review.logic"
MAX_TOKENS = 8000
MAX_FINDINGS = 8
MAX_REFS = 2
TEXT_LIMIT = 30_000
TEXT_WARNING = 12_000
MAX_PARTS = 3
MAX_SPAN = 200
STORED_FACTOR = 2


@dataclass(frozen=True)
class Lengths:
    minimum_quote: int
    quote: int
    note: int
    basis: int


CJK = Lengths(4, 80, 200, 120)
OTHER = Lengths(12, CJK.quote * 2, CJK.note * 2, CJK.basis * 2)


def lengths(language: str) -> Lengths:
    return CJK if language.lower().split("-")[0] in {"zh", "ja", "ko"} else OTHER
