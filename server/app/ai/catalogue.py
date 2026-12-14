import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.ai.types import Unit

type Provider = Literal["anthropic", "openai", "openai_compatible"]
type TextTier = Literal["text.fast", "text.strong"]
PriceMap = dict[Provider, dict[str, dict[Unit, str]]]
PLACEHOLDER = "<model-id>"
DEFAULT_OUTPUT_LIMIT = 8192
type ModelId = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^\S+$")]
type OutputLimit = Annotated[int, Field(gt=0, le=2**31 - 1, strict=True)]


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Provider
    model: ModelId


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tiers: dict[TextTier, tuple[Candidate, ...]]
    roles: dict[str, dict[TextTier, tuple[Candidate, ...]]] = Field(
        default_factory=dict
    )
    output_limits: dict[Provider, dict[ModelId, OutputLimit]] = Field(
        default_factory=dict
    )
    unbounded_output: dict[Provider, frozenset[ModelId]] = Field(default_factory=dict)

    def candidates(self, tier: TextTier, role: str | None) -> tuple[Candidate, ...]:
        return self.roles.get(role or "", {}).get(tier, ()) + self.tiers.get(tier, ())

    def output_limit(self, provider: Provider, model: str) -> int:
        return self.output_limits.get(provider, {}).get(model, DEFAULT_OUTPUT_LIMIT)


def load_catalogue(path: Path) -> Catalogue:
    try:
        value = Catalogue.model_validate(yaml.safe_load(path.read_text("utf-8")))
        if set(value.tiers) != {"text.fast", "text.strong"}:
            raise ValueError
        return value
    except (OSError, yaml.YAMLError, ValidationError, ValueError):
        raise ValueError("Invalid AI catalogue: check INKSTAGE_MODELS_FILE") from None


@dataclass(frozen=True)
class Pricing:
    prices: PriceMap
    official_prices_as_of: date | None


def load_pricing(path: Path) -> Pricing:
    try:
        contents = yaml.safe_load(path.read_text("utf-8"))
        if not isinstance(contents, dict):
            raise ValueError
        as_of = contents.pop("official_prices_as_of", None)
        if as_of is not None:
            as_of = TypeAdapter(date).validate_python(as_of)
        prices = TypeAdapter[PriceMap](PriceMap).validate_python(contents, strict=True)
        if any(
            len(price) > 80 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", price)
            for models in prices.values()
            for units in models.values()
            for price in units.values()
        ):
            raise ValueError
        return Pricing(prices, as_of)
    except (OSError, yaml.YAMLError, ValidationError, ValueError):
        raise ValueError("Invalid AI pricing: check INKSTAGE_PRICING_FILE") from None


def line_cost(quantity: int, price: str | None) -> int | None:
    if price is None:
        return None
    with localcontext() as context:
        context.prec = len(price) + 30
        amount = int(
            (quantity * Decimal(price) * 1000).to_integral_value(rounding=ROUND_HALF_UP)
        )
    # A bad price must never make a completed provider attempt unrecordable.
    return amount if amount <= 2**63 - 1 else None
