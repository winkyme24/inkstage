import json
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.responses import StreamingResponse
from starlette.types import Send

from app.ai.estimate import PlannedCall
from app.ai.metering import MeteredResult, usd
from app.ai.payer import OWN_KEYS, choose_payer
from app.ai.router import AiRouter, ExplicitModel
from app.ai.types import (
    CallContext,
    Capability,
    Message,
    StopReason,
    TextDelta,
    TextRequest,
    Tier,
    Usage,
)
from app.core.auth import CurrentUser
from app.core.errors import AppError, error_response, internal_error_handler
from app.core.user_text import UserText
from app.db.models import Action
from app.db.session import SessionDependency
from app.services.credentials import CredentialRepository

router = APIRouter(prefix="/api/playground")


class PlaygroundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: Tier | None = None
    credential_id: UUID | None = None
    model: UserText | None = Field(
        default=None, min_length=1, max_length=255, pattern=r"^\S+$"
    )
    prompt: UserText | None = Field(default=None, min_length=1)
    messages: list[Message] | None = Field(default=None, min_length=1)
    max_tokens: int = Field(gt=0, le=2**31 - 1, strict=True)
    stream: bool = False
    payer: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_choice(self) -> "PlaygroundInput":
        if (self.prompt is None) == (self.messages is None):
            raise ValueError("Specify prompt or messages")
        if self.tier is not None:
            if self.credential_id is not None or self.model is not None:
                raise ValueError("Choose a tier or an explicit credential and model")
        elif self.credential_id is None or self.model is None:
            raise ValueError("Choose a tier or an explicit credential and model")
        return self

    def text_request(self) -> TextRequest:
        messages = self.messages
        if messages is None:
            assert self.prompt is not None
            messages = [Message(role="user", content=self.prompt)]
        return TextRequest(messages=messages, max_tokens=self.max_tokens)


class PlaygroundOutput(BaseModel):
    text: str
    stop_reason: StopReason
    usage: Usage | None
    cost_usd: str | None
    action_id: UUID
    call_id: UUID
    proxy_reached: bool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def output(result: MeteredResult) -> PlaygroundOutput:
    return PlaygroundOutput(
        text=result.result.text,
        stop_reason=result.result.stop_reason,
        usage=result.result.usage,
        cost_usd=usd(result.cost_nusd),
        action_id=result.action_id,
        call_id=result.call_id,
        proxy_reached=result.proxy_reached,
    )


def event(name: str, data: dict[str, object]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class PlaygroundStream(StreamingResponse):
    def __init__(self, events: AsyncGenerator[str, None]) -> None:
        self.events = events
        super().__init__(
            events,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            # A disconnect can occur while sending a yielded delta, before the
            # generator is resumed. Close it here so the attempt is still metered.
            with CancelScope(shield=True):
                await self.events.aclose()


async def events_for(
    api: AiRouter,
    user_id: UUID,
    tier: Tier,
    text: TextRequest,
    explicit: ExplicitModel | None,
    request: Request,
    payer: str | None = None,
) -> AsyncGenerator[str, None]:
    try:
        async with playground_action(api, user_id, tier, text, payer) as action:
            stream = api.stream_text(
                CallContext(user_id, action.id),
                Capability.TEXT,
                tier,
                text,
                explicit=explicit,
            )
            async with aclosing(stream):
                async for item in stream:
                    if isinstance(item, TextDelta):
                        yield event("delta", {"text": item.text})
                    else:
                        result = output(item).model_dump(mode="json", exclude={"text"})
        yield event("done", result)
    except AppError as exc:
        response = error_response(request, exc)
        yield f"event: error\ndata: {bytes(response.body).decode()}\n\n"
    except Exception as exc:
        response = await internal_error_handler(request, exc)
        yield f"event: error\ndata: {bytes(response.body).decode()}\n\n"


@asynccontextmanager
async def playground_action(
    api: AiRouter, owner: UUID, tier: Tier, text: TextRequest, payer: str | None
) -> AsyncGenerator[Action, None]:
    if payer in (None, OWN_KEYS):
        context = api.meter.open_action(owner, "playground", payer=payer)
    else:
        async with api.meter.read() as session:
            selected = await choose_payer(session, owner, api.meter.payers, payer)
            if selected.reserves:
                raise AppError("ai.payer_playground", 422)
        context = api.open_action(
            owner, "playground", selected.id, [PlannedCall.of(tier, None, text)]
        )
    async with context as action:
        yield action


@router.post(
    "/generate",
    response_model=PlaygroundOutput,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def generate(
    data: PlaygroundInput,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> PlaygroundOutput | StreamingResponse:
    api: AiRouter = request.app.state.ai
    explicit = None
    if data.credential_id is not None and data.model is not None:
        if data.payer not in (None, OWN_KEYS):
            raise AppError("ai.payer_named_credential", 422)
        row = await CredentialRepository(session, user.id).get(data.credential_id)
        explicit = ExplicitModel(row.id, data.model)
    tier: Tier = data.tier or "fast"
    text = data.text_request()
    if data.stream:
        return PlaygroundStream(
            events_for(api, user.id, tier, text, explicit, request, data.payer)
        )
    # The identity and credential reads are finished before provider I/O.
    await session.commit()
    async with playground_action(api, user.id, tier, text, data.payer) as action:
        result = await api.generate_text(
            CallContext(user.id, action.id),
            Capability.TEXT,
            tier,
            text,
            explicit=explicit,
        )
    return output(result)
