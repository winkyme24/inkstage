import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.ai.types import Unit

type Provider = Literal["anthropic", "openai", "openai_compatible"]
type TextTier = Literal["text.fast", "text.strong"]
type PriceMap = dict[Provider, dict[str, dict[Unit, str]]]
PLACEHOLDER = "<model-id>"


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Provider
    model: str = Field(min_length=1, max_length=255, pattern=r"^\S+$")


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tiers: dict[TextTier, tuple[Candidate, ...]]
    roles: dict[str, dict[TextTier, tuple[Candidate, ...]]] = Field(
        default_factory=dict
    )

    def candidates(self, tier: TextTier, role: str | None) -> tuple[Candidate, ...]:
        return self.roles.get(role or "", {}).get(tier, ()) + self.tiers.get(tier, ())


def load_catalogue(path: Path) -> Catalogue:
    try:
        value = Catalogue.model_validate(yaml.safe_load(path.read_text("utf-8")))
        if set(value.tiers) != {"text.fast", "text.strong"}:
            raise ValueError
        return value
    except (OSError, yaml.YAMLError, ValidationError, ValueError):
        raise ValueError("Invalid AI catalogue: check INKSTAGE_MODELS_FILE") from None


def load_pricing(path: Path) -> PriceMap:
    try:
        prices = TypeAdapter[PriceMap](PriceMap).validate_python(
            yaml.safe_load(path.read_text("utf-8")), strict=True
        )
        if any(
            len(price) > 80 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", price)
            for models in prices.values()
            for units in models.values()
            for price in units.values()
        ):
            raise ValueError
        return prices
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
