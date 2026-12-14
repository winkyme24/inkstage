"""Collected explicitly by the CI step that installs the sample wheel."""

import json

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cli import main
from app.core.audit import read_entries
from app.db.session import make_session_factory
from tests.isolation.registry import AccountFactory, extension_contributions
from tests.isolation.test_isolation import assert_cross_owner_isolation
from tests.test_identities import login


async def test_installed_extension_entry_points(
    client: AsyncClient,
    account_factory: AccountFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = "/api/x/suite_sample/ping"
    assert ("GET", path) in extension_contributions().route_allow_list
    assert path in (await client.get("/openapi.json")).json()["paths"]
    assert (await client.get(path)).status_code == 401
    await login(client, (await account_factory()).id)
    response = await client.get(path)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert main(["openapi"]) == 0
    exported = json.loads(capsys.readouterr().out)["paths"]
    assert {"/api/extensions", "/api/features"} <= exported.keys()
    assert all(not path.startswith("/api/x/") for path in exported)


@pytest.mark.parametrize("management", [False, True], ids=["ordinary", "management"])
async def test_installed_extension_owned_routes(
    client: AsyncClient, account_factory: AccountFactory, management: bool
) -> None:
    (resource,) = (
        resource
        for model, resource in extension_contributions().resources.items()
        if model.__tablename__ == "x_suite_sample_records"
    )
    await assert_cross_owner_isolation(resource, management, client, account_factory)


async def test_installed_identity_signs_in_management_account(
    client: AsyncClient, account_factory: AccountFactory, engine: AsyncEngine
) -> None:
    user = await account_factory(management=True, locale="zh-CN")
    assert (await login(client, user.id)).json() == {"management": True}
    profile = (await client.get("/api/current-user")).json()
    assert profile["id"] == str(user.id)
    assert profile["locale"] == "zh-CN"
    assert profile["first_run"] is True
    assert (await client.post("/api/current-user/setup-complete")).status_code == 204
    assert (await client.get("/api/current-user")).json()["first_run"] is False
    assert (await client.post("/api/local/session")).status_code == 404
    async with make_session_factory(engine)() as session:
        (entry,) = await read_entries(session)
    assert entry.actor_id == user.id
    assert entry.action == "x.suite_sample.session.created"
    assert entry.target_type == "session"
    assert entry.details == {}
