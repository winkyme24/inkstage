import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from app.ai.errors import NotSupported, ProviderError
from app.ai.types import ProviderCredential, TextDelta, TextRequest, TextResult, Usage


@dataclass(frozen=True)
class FakeAdapter:
    supports_json_schema = False

    text: str = "Sample response"
    usage: Usage | None = None
    delay: float = 0
    error: type[ProviderError] | None = None
    fail_after_delta: bool = False

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        if request.json_schema is not None:
            raise NotSupported()
        await asyncio.sleep(self.delay)
        credential.usage = self.usage
        if self.error:
            raise self.error()
        return TextResult(text=self.text, stop_reason="end", usage=self.usage)

    async def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]:
        if request.json_schema is not None:
            raise NotSupported()
        await asyncio.sleep(self.delay)
        credential.usage = self.usage
        if self.error and not self.fail_after_delta:
            raise self.error()
        if self.text:
            yield TextDelta(text=self.text)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error()
        yield TextResult(text=self.text, stop_reason="end", usage=self.usage)
