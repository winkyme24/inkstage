import asyncio
from urllib.parse import urlencode
from uuid import UUID

import pytest
from httpx import AsyncClient

from app.core import download_tickets
from app.services.bundle_data import BUNDLE_LIST_LIMITS
from tests.test_identities import preserve_client_session

from .conftest import AccountFactory
from .test_auth import login


async def _export_path(client: AsyncClient) -> str:
    created = await client.post(
        "/api/projects", json={"name": "Sample project", "writing_language": "en"}
    )
    assert created.status_code == 201
    return f"/api/projects/{created.json()['id']}/export"


async def _ticket(client: AsyncClient, export: str, query: str) -> str:
    response = await client.post(export + "/ticket", json={"query": query})
    assert response.status_code == 201, response.json()
    assert response.headers["cache-control"] == "no-store"
    return response.json()["ticket"]


async def test_ticket_requires_cookie_and_matches_one_session_resource_and_query(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    await login(client, user.email)
    export = await _export_path(client)
    other_export = await _export_path(client)
    query = "format=markdown&scope=project"
    ticket = await _ticket(client, export, query)
    url = f"{export}?{query}&ticket={ticket}"
    assert len(ticket) == 43
    assert (await client.head(url)).status_code == 405
    redirect = await client.get(f"{export}/?{query}&ticket={ticket}")
    assert redirect.status_code == 307
    assert ticket not in redirect.headers["location"]
    with preserve_client_session(client):
        client.cookies.clear()
        assert (await client.get(url)).status_code == 401
        assert (
            await client.post(export + "/ticket", json={"query": query})
        ).status_code == 401
        await login(client, user.email)
        assert (await client.get(url)).status_code == 403
    for path in (url.replace("markdown", "bundle"), url.replace(export, other_export)):
        refused = await client.get(path)
        assert refused.json()["error"]["code"] == "auth.download_ticket_invalid"
        assert ticket not in refused.text
    answers = await asyncio.gather(client.get(url), client.get(url))
    assert sorted(response.status_code for response in answers) == [200, 403]
    success = next(response for response in answers if response.status_code == 200)
    assert success.headers["content-disposition"].startswith("attachment;")
    assert success.headers["referrer-policy"] == "no-referrer"
    assert success.headers["cache-control"] == "no-store"


async def test_ticket_expires_and_session_limit_evicts_oldest(
    client: AsyncClient,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await login(client, (await account_factory()).email)
    export = await _export_path(client)
    now = 100
    monkeypatch.setattr(download_tickets, "monotonic", lambda: now)
    tokens = [
        await _ticket(client, export, "format=bundle")
        for _ in range(download_tickets.MAX_PER_SESSION + 1)
    ]
    assert len(set(tokens)) == len(tokens)
    for token, expected in ((tokens[0], 403), (tokens[1], 200)):
        assert (
            await client.get(export, params={"format": "bundle", "ticket": token})
        ).status_code == expected
    now += download_tickets.TICKET_TTL_SECONDS
    assert (
        await client.get(export, params={"format": "bundle", "ticket": tokens[-1]})
    ).status_code == 403


async def test_ticket_accepts_a_full_scene_selection(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    await login(client, (await account_factory()).email)
    export = await _export_path(client)
    query = urlencode(
        [
            ("format", "markdown"),
            ("scope", "scenes"),
            *(
                ("scene_id", str(UUID(int=index)))
                for index in range(1, BUNDLE_LIST_LIMITS["scenes"] + 1)
            ),
        ]
    )
    assert await _ticket(client, export, query)
