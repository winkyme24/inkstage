import pytest
from fastapi import FastAPI, Request
from httpx import AsyncClient


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
@pytest.mark.usefixtures("replace_extension_entry_points")
async def test_safe_request_rejects_writer_hidden_in_a_service(
    app: FastAPI, client: AsyncClient, method: str
) -> None:
    class Service:
        def __init__(self, request: Request) -> None:
            self.writer = request.app.state.write_session_factory

        async def write(self) -> None:
            async with self.writer.begin():
                pass

    @app.api_route("/sample", methods=[method])
    async def sample(request: Request) -> None:
        async def nested() -> None:
            await Service(request).write()

        await nested()

    with pytest.raises(
        AssertionError, match=rf"{method} /sample opened a write session"
    ):
        await client.request(method, "/sample")
