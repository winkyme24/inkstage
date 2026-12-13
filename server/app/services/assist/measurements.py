from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.ai.metering import MeteredResult
from app.ai.types import TextRequest


class CallMeasurement(BaseModel):
    call_id: UUID
    input_characters: Annotated[int, Field(gt=0)]
    output_characters: Annotated[int, Field(gt=0)]
    target_output_characters: Annotated[int, Field(gt=0)] | None = None
    cut_short: bool | None = None


def measured_call(
    request: TextRequest,
    result: MeteredResult,
    target_output_characters: int | None = None,
) -> CallMeasurement | None:
    if not result.result.text or result.result.usage is None:
        return None
    system = request.system_block()
    return CallMeasurement(
        call_id=result.call_id,
        input_characters=(len(system.content) if system else 0)
        + sum(len(block.content) for block in request.messages),
        output_characters=len(result.result.text),
        target_output_characters=target_output_characters,
        cut_short=result.result.stop_reason == "max_tokens"
        or (result.result.usage.token_out or 0) >= request.max_tokens,
    )


def with_measurement(
    manifest: dict[str, object], sample: CallMeasurement | None
) -> dict[str, object]:
    if sample is None:
        return manifest
    existing = manifest.get("measurements")
    values = existing if isinstance(existing, list) else []
    encoded = sample.model_dump(mode="json")
    if encoded in values:
        return manifest
    return {**manifest, "measurements": [*values, encoded]}
