import json
from dataclasses import dataclass
from decimal import Decimal

from app.ai.catalogue import line_cost
from app.ai.types import UNITS, Capability, TextRequest, Tier, Unit

# Fixed framing tokens for the request and for each system/user/assistant block.
FRAMING = {"anthropic": (32, 16), "openai": (32, 16), "openai_compatible": (32, 16)}
MAX_NUSD = 2**63 - 1


@dataclass(frozen=True)
class Expected:
    input_low: int
    input_high: int
    output_low: int
    output_high: int


@dataclass(frozen=True)
class PlannedCall:
    capability: Capability
    tier: Tier
    role: str | None
    input_bytes: int
    messages: int
    max_tokens: int
    expected: Expected | None = None
    needs_output_tokens: int | None = None
    schema_bytes: int = 0

    @property
    def input_size(self) -> int:
        return (
            self.input_bytes
            + self.schema_bytes
            + self.messages * max(frame for _, frame in FRAMING.values())
        )

    @classmethod
    def of(
        cls,
        tier: Tier,
        role: str | None,
        request: TextRequest,
        expected: Expected | None = None,
    ) -> "PlannedCall":
        system = request.system_block()
        blocks = [message.content for message in request.messages]
        if system is not None:
            blocks.append(system.content)
        schema = request.json_schema
        return cls(
            Capability.TEXT,
            tier,
            role,
            sum(
                len(value.encode("utf-8")) for value in (*blocks, *(request.stop or []))
            ),
            len(blocks),
            request.max_tokens,
            expected,
            request.needs_output_tokens,
            len(
                json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode(
                    "utf-8"
                )
            )
            if schema is not None
            else 0,
        )


@dataclass(frozen=True)
class PairBound:
    provider: str
    model: str
    input_tokens: int
    output_tokens: int | None
    ceiling_nusd: int | None
    expected_nusd: tuple[int, int] | None


@dataclass(frozen=True)
class CallEstimate:
    candidates: tuple[PairBound, ...]
    ceiling_nusd: int | None
    expected_nusd: tuple[int, int] | None
    input_size: int

    @property
    def input_tokens(self) -> int:
        return max((pair.input_tokens for pair in self.candidates), default=0)

    @property
    def output_tokens(self) -> int | None:
        outputs = [
            pair.output_tokens
            for pair in self.candidates
            if pair.output_tokens is not None
        ]
        return max(outputs, default=0) if len(outputs) == len(self.candidates) else None


@dataclass(frozen=True)
class Estimate:
    calls: tuple[CallEstimate, ...]
    ceiling_nusd: int | None
    expected_nusd: tuple[int, int] | None

    @property
    def input_tokens(self) -> int:
        return sum(call.input_tokens for call in self.calls)

    @property
    def output_tokens(self) -> int | None:
        outputs = [
            call.output_tokens for call in self.calls if call.output_tokens is not None
        ]
        return sum(outputs) if len(outputs) == len(self.calls) else None

    @classmethod
    def of(cls, calls: list[CallEstimate]) -> "Estimate":
        ceilings = [
            call.ceiling_nusd for call in calls if call.ceiling_nusd is not None
        ]
        ranges = [
            call.expected_nusd for call in calls if call.expected_nusd is not None
        ]
        return cls(
            tuple(calls),
            sum(ceilings) if len(ceilings) == len(calls) else None,
            (sum(low for low, _ in ranges), sum(high for _, high in ranges))
            if calls and len(ranges) == len(calls)
            else None,
        )


def bound(
    plan: PlannedCall,
    provider: str,
    model: str,
    output_limit: int,
    prices: dict[Unit, str],
    *,
    bounded_output: bool,
    supports_schema: bool,
) -> PairBound:
    request_frame, message_frame = FRAMING[provider]
    inputs = plan.input_bytes + request_frame + plan.messages * message_frame
    if supports_schema:
        inputs += plan.schema_bytes
    outputs = min(plan.max_tokens, output_limit)
    ceiling = None
    expected = None
    input_prices = [price for unit, price in prices.items() if unit != "token_out"]
    dearest = max(input_prices, key=Decimal, default=None)
    if bounded_output and all(unit in prices for unit in UNITS):
        input_cost = line_cost(inputs, dearest)
        output_cost = line_cost(outputs, prices["token_out"])
        if input_cost is not None and output_cost is not None:
            # Three input lines can round up independently at fractional nano rates.
            rounding = int(
                any(rate.partition(".")[2][3:].strip("0") for rate in input_prices)
            )
            ceiling = input_cost + output_cost + rounding
            if ceiling > MAX_NUSD:
                ceiling = None
    if (sample := plan.expected) is not None:
        output_price = prices.get("token_out")
        low = line_cost(min(inputs, sample.input_low), prices.get("token_in"))
        high = line_cost(min(inputs, sample.input_high), dearest)
        out_low = line_cost(
            min(outputs, sample.output_low) if bounded_output else sample.output_low,
            output_price,
        )
        out_high = line_cost(
            min(outputs, sample.output_high) if bounded_output else sample.output_high,
            output_price,
        )
        if (
            low is not None
            and high is not None
            and out_low is not None
            and out_high is not None
        ):
            expected = (low + out_low, high + out_high)
    return PairBound(
        provider, model, inputs, outputs if bounded_output else None, ceiling, expected
    )
