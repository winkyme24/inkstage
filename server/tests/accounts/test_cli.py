import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import Column, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cli import execute, parser
from app.core.config import SERVER_DIR, Settings
from app.core.errors import AppError
from app.db.models.accounts import LoginSession, User
from app.db.models.audit import AuditLog
from app.db.session import make_session_factory

from .conftest import SAMPLE_PASSWORD, AccountFactory
from .test_auth import login


async def invoke(
    settings: Settings, *arguments: str, password: str | None = None
) -> list[dict[str, object]]:
    return await execute(parser().parse_args(arguments), settings, password)


async def test_cli_lifecycle_and_audit(
    settings: Settings,
    engine: AsyncEngine,
    increasing_created_at: Callable[[Column[datetime]], None],
) -> None:
    increasing_created_at(AuditLog.__table__.c.created_at)
    admin = (
        await invoke(
            settings,
            "create-admin",
            "--email",
            "ADMIN@example.test",
            password=SAMPLE_PASSWORD,
        )
    )[0]
    user = (
        await invoke(
            settings,
            "create-user",
            "--email",
            "user@example.test",
            "--role",
            "user",
            "--display-name",
            "Invented name",
            password=SAMPLE_PASSWORD,
        )
    )[0]
    await invoke(
        settings, "set-role", "--email", "user@example.test", "--role", "operator"
    )
    await invoke(settings, "disable-user", "--email", "user@example.test")
    await invoke(settings, "enable-user", "--email", "user@example.test")
    await invoke(
        settings,
        "reset-password",
        "--email",
        "user@example.test",
        password="reset-sample-123",
    )
    await invoke(
        settings,
        "reset-password",
        "--email",
        "admin@example.test",
        password="reset-admin-123",
    )
    entries = await invoke(settings, "audit", "list", "--limit", "100")
    assert len(entries) == 7
    assert all(
        entry["actor_role"] == "system" and entry["actor_id"] is None
        for entry in entries
    )
    assert [entry["action"] for entry in reversed(entries)] == [
        "user.created",
        "user.created",
        "user.role_changed",
        "user.disabled",
        "user.enabled",
        "user.password_reset",
        "user.password_reset",
    ]
    serialized = json.dumps(entries)
    assert SAMPLE_PASSWORD not in serialized
    assert "Invented name" not in serialized
    assert "example.test" not in serialized
    async with make_session_factory(engine)() as session:
        saved_admin = await session.get(User, UUID(str(admin["id"])))
        saved_user = await session.get(User, UUID(str(user["id"])))
        assert not saved_admin.must_change_password
        assert saved_user.must_change_password
        assert saved_admin.password_hash.startswith("$argon2id$")
        assert saved_user.password_hash.startswith("$argon2id$")
        all_entries = list((await session.scalars(select(AuditLog))).all())
        assert len(all_entries) == 8
        assert "audit.listed" in {entry.action for entry in all_entries}


async def test_cli_refusals(settings: Settings, engine: AsyncEngine) -> None:
    await invoke(
        settings,
        "create-admin",
        "--email",
        "admin@example.test",
        password=SAMPLE_PASSWORD,
    )
    for command in [
        ("create-admin", "--email", "second@example.test"),
        ("create-user", "--email", "admin@example.test", "--role", "user"),
        ("set-role", "--email", "admin@example.test", "--role", "user"),
        ("disable-user", "--email", "admin@example.test"),
        ("enable-user", "--email", "admin@example.test"),
        ("disable-user", "--email", "missing@example.test"),
    ]:
        with pytest.raises(AppError):
            await invoke(
                settings,
                *command,
                password=SAMPLE_PASSWORD if command[0].startswith("create") else None,
            )
    with pytest.raises(SystemExit):
        parser().parse_args(
            ["set-role", "--email", "user@example.test", "--role", "admin"]
        )
    with pytest.raises(SystemExit):
        parser().parse_args(
            ["create-user", "--email", "user@example.test", "--role", "admin"]
        )
    async with make_session_factory(engine)() as session:
        assert len(list((await session.scalars(select(User))).all())) == 1
        assert len(list((await session.scalars(select(AuditLog))).all())) == 1


@pytest.mark.parametrize("command", ["set-role", "disable-user", "reset-password"])
async def test_cli_session_revocation(
    command: str,
    settings: Settings,
    engine: AsyncEngine,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    arguments = [command, "--email", user.email]
    if command == "set-role":
        arguments += ["--role", "operator"]
    await invoke(
        settings,
        *arguments,
        password="new-password-123" if command == "reset-password" else None,
    )
    assert (await client.get("/api/auth/me")).status_code == 401
    async with make_session_factory(engine)() as session:
        assert list((await session.scalars(select(LoginSession))).all()) == []


def test_cli_refuses_password_argument_without_echo(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        parser().parse_args(
            [
                "create-admin",
                "--email",
                "sample@example.test",
                "--password",
                "accidental-secret-marker",
            ]
        )
    output = capsys.readouterr()
    assert "accidental-secret-marker" not in output.out + output.err
    assert "invalid command arguments" in output.err


async def test_cli_pagination(settings: Settings) -> None:
    await invoke(
        settings,
        "create-admin",
        "--email",
        "admin@example.test",
        password=SAMPLE_PASSWORD,
    )
    await invoke(
        settings,
        "create-user",
        "--email",
        "user@example.test",
        "--role",
        "user",
        password=SAMPLE_PASSWORD,
    )
    first = await invoke(settings, "audit", "list", "--limit", "1")
    older = await invoke(settings, "audit", "list", "--before", str(first[0]["id"]))
    assert len(older) == 1
    assert older[0]["id"] != first[0]["id"]
    with pytest.raises(ValueError):
        await invoke(settings, "audit", "list", "--limit", "0")


async def test_actual_cli_stdin_and_http_acceptance(
    settings: Settings, client: AsyncClient, engine: AsyncEngine
) -> None:
    env = dict(os.environ)
    env.update(
        INKSTAGE_DATABASE_URL=settings.database_url,
        INKSTAGE_ARGON2_TIME_COST="1",
        INKSTAGE_ARGON2_MEMORY_COST="8",
        INKSTAGE_ARGON2_PARALLELISM="1",
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.cli",
        "create-admin",
        "--email",
        "admin@example.test",
        "--password-stdin",
        cwd=SERVER_DIR,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate((SAMPLE_PASSWORD + "\n").encode())
    assert process.returncode == 0, stderr.decode()
    assert SAMPLE_PASSWORD.encode() not in stdout + stderr
    await login(client, "admin@example.test")
    assert (
        await client.post(
            "/api/auth/password",
            json={
                "current_password": SAMPLE_PASSWORD,
                "new_password": "new-admin-pass-123",
            },
        )
    ).status_code == 204
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401
