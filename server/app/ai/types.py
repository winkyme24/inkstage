from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.user_text import UserText


class Capability(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    THREE_D = "three_d"


type Tier = Literal["fast", "strong"]
type StopReason = Literal["end", "max_tokens", "stop", "refusal"]
type MessageRole = Literal["user", "assistant"]
type Unit = Literal["token_in", "token_cache_write", "token_cache_read", "token_out"]
UNITS: tuple[Unit, ...] = (
    "token_in",
    "token_cache_write",
    "token_cache_read",
    "token_out",
)


@dataclass(frozen=True)
class CallContext:
    user: UUID
    action_id: UUID
    project_id: UUID | None = None
    role: str | None = None


class TextBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: UserText = Field(min_length=1)
    cache: bool = False


class Message(TextBlock):
    role: MessageRole


class TextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system: TextBlock | str | None = None
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(gt=0, le=2**31 - 1, strict=True)
    needs_output_tokens: int | None = Field(
        default=None, gt=0, le=2**31 - 1, strict=True
    )
    temperature: float | None = Field(default=None, ge=0, le=2)
    stop: list[str] | None = None
    json_schema: dict[str, object] | None = None

    def system_block(self) -> TextBlock | None:
        if isinstance(self.system, str):
            return TextBlock(content=self.system) if self.system else None
        return self.system


class Usage(BaseModel):
    model_config = ConfigDict(
        frozen=True, json_schema_serialization_defaults_required=True
    )
    token_in: int | None = Field(ge=0, le=2**63 - 1)
    token_cache_write: int | None = Field(default=0, ge=0, le=2**63 - 1)
    token_cache_read: int | None = Field(default=0, ge=0, le=2**63 - 1)
    token_out: int | None = Field(ge=0, le=2**63 - 1)
    token_reasoning: int | None = Field(default=0, ge=0, le=2**63 - 1)

    @property
    def billable_counts_complete(self) -> bool:
        return all(getattr(self, unit) is not None for unit in UNITS)


class TextDelta(BaseModel):
    text: str


class TextResult(BaseModel):
    text: str
    stop_reason: StopReason
    usage: Usage | None
    provider_request_id: str | None = None


@dataclass
class ProviderCredential:
    model: str
    key: str = field(repr=False)
    base_url: str | None = field(default=None, repr=False)
    # Updated as providers report data, including before a stream is interrupted.
    usage: Usage | None = None
    request_id: str | None = None
    response_started: bool = False
    response_has_content: bool = False
    response_completed: bool = False
    proxy_reached: bool | None = None
    request_started: bool | None = None
    refused_before_work: bool = False
    preserve_reported_usage: bool = False


class TextAdapter(Protocol):
    supports_json_schema: bool

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult: ...

    def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]: ...
