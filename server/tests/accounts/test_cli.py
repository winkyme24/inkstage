import asyncio
import os
import sys
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cli import execute, parser
from app.core.config import SERVER_DIR, Settings
from app.core.identity.local import SESSION_KEY_HEADER, LocalStartupError
from app.db.models.accounts import LoginSession, User
from app.db.models.audit import AuditLog
from app.db.session import make_session_factory
from app.main import create_app

from .conftest import SAMPLE_PASSWORD, AccountFactory


async def invoke(
    settings: Settings, *arguments: str, password: str | None = None
) -> list[dict[str, object]]:
    return await execute(parser().parse_args(arguments), settings, password)


@pytest.mark.parametrize(
    "argv",
    [
        ["create-admin", "--email", "admin@example.test"],
        ["create-user", "--email", "user@example.test"],
        ["set-role", "--email", "user@example.test"],
        ["disable-user", "--email", "user@example.test"],
        ["enable-user", "--email", "user@example.test"],
        ["audit", "list"],
        ["audit"],
    ],
)
def test_removed_account_commands_are_unknown(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        parser().parse_args(argv)
    assert exc.value.code == 2
    assert "invalid command arguments" in capsys.readouterr().err


async def test_cli_reset_password_updates_owner_revokes_sessions_and_audits(
    settings: Settings,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory(local_owner=True, must_change=True)
    app = create_app(settings, extensions=())
    origin = "http://127.0.0.1:8000"
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url=origin,
            headers={"Origin": origin},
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
        assert (await client.get("/api/current-user")).status_code == 200

        result = await invoke(settings, "reset-password", password="new-owner-pass-123")
        assert result == [{"id": str(owner.id), "status": "ok"}]
        assert (await client.get("/api/current-user")).status_code == 401

    async with make_session_factory(engine)() as session:
        saved = await session.get(User, owner.id)
        assert saved is not None
        assert saved.password_hash.startswith("$argon2id$")
        assert not saved.must_change_password
        assert list((await session.scalars(select(LoginSession))).all()) == []
        entries = list((await session.scalars(select(AuditLog))).all())
        assert [entry.action for entry in entries] == ["local.password_reset"]
        assert entries[0].actor_id == owner.id
        assert entries[0].target_id == owner.id


async def test_cli_reset_password_refuses_missing_owner(settings: Settings) -> None:
    with pytest.raises(LocalStartupError, match="local_owner_missing"):
        await invoke(settings, "reset-password", password="new-owner-pass-123")


def test_cli_refuses_password_argument_without_echo(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        parser().parse_args(
            ["reset-password", "--password", "accidental-secret-marker"]
        )
    output = capsys.readouterr()
    assert "accidental-secret-marker" not in output.out + output.err
    assert "invalid command arguments" in output.err


async def test_actual_cli_reset_password_stdin(
    settings: Settings,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory(local_owner=True, password=None)
    env = dict(os.environ)
    env.update(
        INKSTAGE_DATABASE_URL=settings.database_url,
        INKSTAGE_ARGON2_TIME_COST="1",
        INKSTAGE_ARGON2_MEMORY_COST="8",
        INKSTAGE_ARGON2_PARALLELISM="1",
    )
    new_password = "stdin-reset-pass-123"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.cli",
        "reset-password",
        "--password-stdin",
        cwd=SERVER_DIR,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate((new_password + "\n").encode())
    assert process.returncode == 0, stderr.decode()
    assert new_password.encode() not in stdout + stderr
    async with make_session_factory(engine)() as session:
        saved = await session.get(User, UUID(str(owner.id)))
        assert saved is not None and saved.password_hash.startswith("$argon2id$")
