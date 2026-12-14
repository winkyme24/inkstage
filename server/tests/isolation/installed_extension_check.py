"""Collected explicitly by the CI step that installs the sample wheel."""

import json

import pytest
from httpx import AsyncClient

from app.cli import main
from app.core.permissions import Role
from tests.accounts.conftest import AccountFactory
from tests.isolation.registry import extension_contributions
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
    await login(client, (await account_factory()).email)
    response = await client.get(path)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert main(["openapi"]) == 0
    exported = json.loads(capsys.readouterr().out)["paths"]
    assert {"/api/extensions", "/api/features"} <= exported.keys()
    assert all(not path.startswith("/api/x/") for path in exported)


@pytest.mark.parametrize("other_role", [Role.USER, Role.ADMIN])
async def test_installed_extension_owned_routes(
    client: AsyncClient, account_factory: AccountFactory, other_role: Role
) -> None:
    (resource,) = (
        resource
        for model, resource in extension_contributions().resources.items()
        if model.__tablename__ == "x_suite_sample_records"
    )
    await assert_cross_owner_isolation(resource, other_role, client, account_factory)
