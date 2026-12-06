import asyncio
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.errors import InvalidRequest
from app.ai.providers.http import http_client
from app.cli import execute, main, parser
from app.core.config import Settings
from app.core.crypto import generate_master_key, master_keyring
from app.core.errors import AppError
from app.core.ownership import unscoped
from app.db.models import AuditLog, Credential
from app.db.session import make_session_factory
from app.services.credentials import CredentialRepository, reveal_for_call
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login


async def test_credential_lifecycle(
    client: AsyncClient,
    settings: Settings,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    collection = "/api/me/credentials"
    key = "invented-long-sample-abcd"
    data = {
        "provider": "openai",
        "label": "Sample",
        "key": f" \t{key}\r\n",
        "tier_models": {"text.fast": "sample-model"},
        "monthly_cap_usd": "9223372036.854775807",
        "priority": -5,
    }
    response = await client.post(collection, json=data)
    assert response.status_code == 201
    result = response.json()
    identifier = UUID(result["id"])
    assert result["masked_key"] == "…abcd"
    assert result["tier_models"] == data["tier_models"]
    assert result["monthly_cap_usd"] == data["monthly_cap_usd"]
    assert result["priority"] == -5
    assert "key" not in result and "encrypted_key" not in result
    assert key not in response.text
    async with make_session_factory(engine)() as session:
        repo = CredentialRepository(session, user.id)
        row = await repo.get(identifier)
        assert row.encrypted_key is not None and row.encrypted_key != key.encode()
        assert row.encrypted_key.decode() not in response.text
        assert row.encrypted_key.decode() not in (await client.get(collection)).text
        assert row.monthly_cap_nusd == 2**63 - 1
        assert (
            await reveal_for_call(
                repo, identifier, master_keyring(settings.master_keys)
            )
            == key
        )

    conflict = await client.post(collection, json=data)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "credentials.duplicate_label"
    path = f"{collection}/{identifier}"
    assert (await client.patch(path, json={"key": key})).status_code == 422
    assert (
        await client.patch(path, json={"base_url": "https://unused.example.test"})
    ).status_code == 422
    rounded = await client.patch(path, json={"monthly_cap_usd": "0.0000000010"})
    assert rounded.status_code == 422
    assert rounded.json()["error"]["code"] == "validation_failed"
    disabled = await client.patch(
        path, json={"status": "disabled", "monthly_cap_usd": "0.000000001"}
    )
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["monthly_cap_usd"] == "0.000000001"
    assert key not in disabled.text
    assert (await client.patch(path, json={"monthly_cap_usd": None})).json()[
        "monthly_cap_usd"
    ] is None
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(collection)).json() == []
    assert (await client.delete(path)).status_code == 404
    assert (await client.patch(path, json={"status": "active"})).status_code == 404
    with unscoped("test retained credential tombstone"):
        async with make_session_factory(engine)() as session:
            row = await session.get(Credential, identifier)
            assert row is not None and row.revoked_at is not None
            assert row.encrypted_key is None and row.key_last4 == ""

    data["key"] = "short"
    replacement = await client.post(collection, json=data)
    assert replacement.status_code == 201
    assert replacement.json()["masked_key"] == "…"
    assert "short" not in replacement.text


@pytest.mark.parametrize(
    "changes",
    [
        {"key": " \t\r\n"},
        {"tier_models": {"text.unknown": "invented"}},
        {"tier_models": {"text.fast": 7}},
        {"monthly_cap_usd": 0.1},
        {"monthly_cap_usd": "-0.01"},
        {"monthly_cap_usd": "0.0000000005"},
        {"monthly_cap_usd": "9223372036.854775808"},
        {"base_url": "https://example.test"},
        {"provider": "openai_compatible"},
        {"provider": "openai_compatible", "base_url": "http://127.0.0.1"},
    ],
)
async def test_credential_invalid_input(
    changes: dict[str, object],
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    data = {"provider": "openai", "label": "Sample", "key": "invented-sample"}
    response = await client.post("/api/me/credentials", json={**data, **changes})
    assert response.status_code == 422
    assert "invented-sample" not in response.text


async def test_rotate_reencrypts_all_and_rolls_back_on_unknown_key(
    engine: AsyncEngine,
    settings: Settings,
    account_factory: AccountFactory,
) -> None:
    old, primary, unrelated = [generate_master_key() for _ in range(3)]
    owner, other = await account_factory(), await account_factory()
    ciphertext = [
        master_keyring(old).encrypt(b"invented-old"),
        master_keyring(unrelated).encrypt(b"invented-other"),
    ]
    ids = []
    async with make_session_factory(engine).begin() as session:
        for account, token in zip((owner, other), ciphertext, strict=True):
            row = await CredentialRepository(session, account.id).add(
                "Sample", provider="openai", encrypted_key=token, key_last4=""
            )
            ids.append(row.id)

    command = parser().parse_args(["rotate-master-keys"])
    settings.master_keys = f"{primary},{old}"
    async with make_session_factory(engine)() as session:
        repo = CredentialRepository(session, owner.id)
        assert (
            await reveal_for_call(repo, ids[0], master_keyring(settings.master_keys))
            == "invented-old"
        )
    with pytest.raises(AppError, match="credentials.unreadable"):
        await execute(command, settings)
    async with make_session_factory(engine)() as session:
        repo = CredentialRepository(session, owner.id)
        assert (await repo.get(ids[0])).encrypted_key == ciphertext[0]
        assert await session.scalar(select(AuditLog)) is None

    settings.master_keys += f",{unrelated}"
    assert await execute(command, settings) == [{"rotated": 2}]
    async with make_session_factory(engine)() as session:
        entry = (await session.scalars(select(AuditLog))).one()
        assert entry.actor_role == "system"
        assert entry.action == "credentials.master_keys_rotated"
        assert entry.details == {"fields": ["encrypted_key"]}
        for account, identifier, original in zip(
            (owner, other),
            ids,
            ciphertext,
            strict=True,
        ):
            repo = CredentialRepository(session, account.id)
            assert (await repo.get(identifier)).encrypted_key != original
            assert (
                await reveal_for_call(
                    repo,
                    identifier,
                    master_keyring(primary),
                )
            ).startswith("invented-")


async def test_compatible_credential_respects_private_url_setting(
    client: AsyncClient,
    settings: Settings,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    path = "/api/me/credentials"
    data = {
        "label": "Local sample",
        "provider": "openai_compatible",
        "key": "invented-api-key-sample",
        "base_url": "http://127.0.0.1:8001/v1",
        "tier_models": {"text.strong": "local-test-model"},
    }
    assert (await client.post(path, json=data)).status_code == 422
    settings.allow_private_base_urls = True
    created = await client.post(path, json=data)
    assert created.status_code == 201
    assert created.json()["base_url"] == data["base_url"]
    assert created.json()["tier_models"] == data["tier_models"]
    assert data["key"] not in created.text


def test_generate_cli_without_config(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["generate-master-key"]) == 0
    generated = capsys.readouterr().out.strip()
    assert master_keyring(generated).encrypt(b"invented")


async def test_save_credential_uses_configured_dns_timeout(
    client: AsyncClient,
    settings: Settings,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    settings.dns_timeout_seconds = 0.01
    cancelled = asyncio.Event()

    async def slow_resolution(*args: object, **kwargs: object) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    with monkeypatch.context() as dns:
        dns.setattr(asyncio.get_running_loop(), "getaddrinfo", slow_resolution)
        result = await asyncio.wait_for(
            client.post(
                "/api/me/credentials",
                json={
                    "provider": "openai_compatible",
                    "label": "Sample",
                    "key": "invented-key",
                    "base_url": "https://slow.example.test",
                },
            ),
            timeout=1,
        )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "credentials.invalid_base_url"
    assert cancelled.is_set()


async def test_private_override_refuses_link_local_at_save_and_call(
    client: AsyncClient, settings: Settings, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    await login(client, user.email)
    settings.allow_private_base_urls = True
    for host in ("169.254.1.2", "[fe80::1]", "[::ffff:169.254.1.2]"):
        url = f"http://{host}/v1"
        result = await client.post(
            "/api/me/credentials",
            json={
                "provider": "openai_compatible",
                "label": "Sample",
                "key": "invented-key",
                "base_url": url,
            },
        )
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "credentials.invalid_base_url"
        with pytest.raises(InvalidRequest):
            async with await http_client(settings, url):
                pytest.fail("Link-local address passed call-time validation")
