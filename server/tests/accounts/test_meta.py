import tomllib
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import SERVER_DIR, Settings
from app.core.identity.local import SESSION_KEY_HEADER
from app.db.models.accounts import Status
from app.main import create_app

from .conftest import SAMPLE_PASSWORD, AccountFactory


@pytest.mark.parametrize("status", [None, Status.ACTIVE, Status.DISABLED])
async def test_public_metadata(
    client: AsyncClient,
    settings: Settings,
    account_factory: AccountFactory,
    status: Status | None,
) -> None:
    if status is not None:
        await account_factory(status=status)
    settings.supported_locales = ("zh-CN", "en")
    settings.default_locale = "zh-CN"
    with (SERVER_DIR / "pyproject.toml").open("rb") as project_file:
        version = tomllib.load(project_file)["project"]["version"]
    response = await client.get("/api/meta")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "version": version,
        "network_password": False,
        "public_url": None,
        "supported_locales": ["zh-CN", "en"],
        "default_locale": "zh-CN",
        "official_prices_as_of": "2026-12-13",
    }


async def test_forced_password_change_can_load_meta_and_web(
    settings: Settings, account_factory: AccountFactory, tmp_path: Path
) -> None:
    directory = tmp_path / "dist"
    directory.mkdir()
    (directory / "index.html").write_text("<main>Sample app</main>", encoding="utf-8")
    settings.web_dir = directory
    app = create_app(settings, extensions=())
    await account_factory(local_owner=True, must_change=True)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        token = app.state.identity.issue_handoff()
        start = await client.post("/api/local/session", json={"token": token})
        unlocked = await client.post(
            "/api/local/session/password",
            json={"challenge": start.json()["challenge"], "password": SAMPLE_PASSWORD},
        )
        assert unlocked.status_code == 200
        client.headers[SESSION_KEY_HEADER] = unlocked.json()["session_key"]
        blocked = await client.get("/api/health")
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "auth.password_change_required"
        metadata = await client.get("/api/meta")
        assert metadata.status_code == 200
        assert metadata.json()["network_password"] is False
        assert (await client.get("/api/missing")).status_code == 404
        assert (await client.get("/password")).text == "<main>Sample app</main>"


@pytest.mark.parametrize(
    ("public_url", "origin", "secure"),
    [
        ("http://127.0.0.1:47600/", "http://127.0.0.1:47600", False),
        ("https://INKSTAGE.EXAMPLE:443/", "https://inkstage.example", True),
    ],
)
async def test_public_url_controls_origin_and_cookie(
    settings: Settings,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    public_url: str,
    origin: str,
    secure: bool,
) -> None:
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", public_url)
    monkeypatch.delenv("INKSTAGE_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("INKSTAGE_COOKIE_SECURE", raising=False)
    configured = Settings(
        _env_file=None,
        **settings.model_dump(
            exclude={"public_url", "cookie_secure", "allowed_origins"}
        ),
    )
    configured.local_network = secure
    app = create_app(configured, extensions=())
    await account_factory(local_owner=True)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client,
    ):
        if secure:
            payload: dict[str, str] = {"password": SAMPLE_PASSWORD}
            endpoint = "/api/local/session/password"
        else:
            payload = {"token": app.state.identity.issue_handoff()}
            endpoint = "/api/local/session"
        mismatch = await client.post(
            endpoint,
            headers={"Origin": "http://localhost:47600"},
            json=payload,
        )
        assert mismatch.status_code == 403
        assert mismatch.json()["error"]["code"] == "auth.origin_not_allowed"
        if not secure:
            start = await client.post(
                endpoint, headers={"Origin": origin}, json=payload
            )
            assert start.status_code == 200
            match = await client.post(
                "/api/local/session/password",
                headers={"Origin": origin},
                json={
                    "challenge": start.json()["challenge"],
                    "password": SAMPLE_PASSWORD,
                },
            )
        else:
            match = await client.post(
                endpoint, headers={"Origin": origin}, json=payload
            )
        assert match.status_code == 200
        cookie = match.headers["set-cookie"]
        assert ("; Secure" in cookie) == secure
        assert "; HttpOnly" in cookie and "; SameSite=strict" in cookie
        assert (await client.get("/api/meta")).json()["public_url"] == origin
