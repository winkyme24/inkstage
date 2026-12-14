import asyncio
import logging
from pathlib import Path

import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient
from pydantic import HttpUrl
from starlette.types import Receive, Scope, Send

from app.core.config import Settings
from app.main import create_app


@pytest.mark.parametrize(
    "path", ["/api", "/api/missing", "/projects", "/assets/sample.css"]
)
async def test_rejects_wrong_host_before_routing(settings: Settings, path: str) -> None:
    app = create_app(settings)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as client:
        for host in ("unrelated.example", "localhost:8001", "localhost:8000.evil"):
            response = await client.get(path, headers={"host": host})
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "auth.host_not_allowed"
        response = await client.get(
            path, headers={"host": "unrelated.example", "accept-language": "zh"}
        )
        assert response.json()["error"]["message"] == "请使用已配置的地址打开墨台。"
        duplicate = await client.get(
            path, headers=[("host", "localhost:8000"), ("host", "unrelated.example")]
        )
        assert duplicate.status_code == 403


async def test_protection_uses_listener_port_and_configured_proxy_origin(
    settings: Settings, tmp_path: Path
) -> None:
    (tmp_path / "index.html").write_text("Sample page", encoding="utf-8")
    settings.web_dir = tmp_path
    settings.public_url = HttpUrl("https://inkstage.example")
    settings.local_network = True
    settings.allowed_origins = ("https://inkstage.example",)
    app = create_app(settings)

    async def proxy(scope: Scope, receive: Receive, send: Send) -> None:
        await app({**scope, "server": ("0.0.0.0", 8000)}, receive, send)

    async with AsyncClient(
        transport=ASGITransport(app=proxy), base_url="wss://inkstage.example"
    ) as client:
        bad_scheme = await client.get("/")
        assert bad_scheme.json()["error"]["code"] == "auth.host_not_allowed"

    async with AsyncClient(
        transport=ASGITransport(app=proxy), base_url="http://127.0.0.1:8000"
    ) as client:
        for host in (
            "127.0.0.1:8000",
            "localhost:8000",
            "[::1]:8000",
            "Inkstage.example",
        ):
            assert (await client.get("/", headers={"host": host})).text == "Sample page"
        headers = {"host": "inkstage.example", "origin": "https://INKSTAGE.EXAMPLE:443"}
        assert (await client.post("/api/missing", headers=headers)).status_code == 404
        for origin in ("http://inkstage.example", "https://inkstage.example:444"):
            denied = await client.post(
                "/api/missing", headers={**headers, "origin": origin}
            )
            assert denied.json()["error"]["code"] == "auth.origin_not_allowed"
        settings.public_url = None
        settings.local_network = False
        assert (await client.get("/")).json()["error"][
            "code"
        ] == "auth.host_not_allowed"


async def test_origin_and_fetch_metadata_apply_only_to_api(
    settings: Settings, tmp_path: Path
) -> None:
    (tmp_path / "index.html").write_text("Sample page", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/sample.css").write_text("body {}", encoding="utf-8")
    settings.web_dir = tmp_path
    app = create_app(settings)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000"
    ) as client:
        cross_site = {"sec-fetch-site": "cross-site"}
        for path in ("/", "/assets/sample.css", "/apix"):
            assert (await client.get(path, headers=cross_site)).status_code == 200
        for method in ("GET", "HEAD", "OPTIONS", "POST", "PATCH", "DELETE"):
            denied = await client.request(method, "/api/missing", headers=cross_site)
            assert denied.status_code == 403
            if method != "HEAD":
                assert denied.json()["error"]["code"] == "auth.cross_site_not_allowed"
        for method in ("GET", "HEAD", "OPTIONS"):
            assert (await client.request(method, "/api/missing")).status_code == 404
        for headers in ({}, {"origin": "null"}, {"origin": "http://127.0.0.1:8001"}):
            denied = await client.post("/api/missing", headers=headers)
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "auth.origin_not_allowed"
        assert (
            await client.post(
                "/api/missing", headers={"origin": str(client.base_url).rstrip("/")}
            )
        ).status_code == 404


async def test_uvicorn_access_log_omits_query(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app(settings)
    listening = asyncio.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets)
            listening.set()

    server = Server(
        uvicorn.Config(app, port=0, lifespan="off", log_config=None, http="h11")
    )
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        task = asyncio.create_task(server.serve())
        try:
            async with asyncio.timeout(5):
                await listening.wait()
                port = server.servers[0].sockets[0].getsockname()[1]
                async with AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                    response = await client.get("/api/absent?ticket=sample-ticket")
                    assert response.status_code == 404
        finally:
            server.should_exit = True
            await task
    assert "/api/absent HTTP/1.1" in caplog.text
    assert "sample-ticket" not in caplog.text


async def test_websocket_denied_before_routing(settings: Settings) -> None:
    app = create_app(settings)
    messages = []

    async def receive() -> dict:
        raise AssertionError("Unexpected receive")

    async def send(message: dict) -> None:
        messages.append(message)

    await app({"type": "websocket"}, receive, send)
    assert messages == [{"type": "websocket.close", "code": 1008}]
