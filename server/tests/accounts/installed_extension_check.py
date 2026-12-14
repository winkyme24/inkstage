"""Collected explicitly by the CI step that installs the sample wheel."""

from httpx import AsyncClient

from tests.isolation.registry import extension_contributions

from .conftest import AccountFactory
from .test_auth import login


async def test_installed_extension_entry_points(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    path = "/api/x/suite_sample/ping"
    assert ("GET", path) in extension_contributions().route_allow_list
    assert path in (await client.get("/openapi.json")).json()["paths"]
    assert (await client.get(path)).status_code == 401
    await login(client, (await account_factory()).email)
    response = await client.get(path)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
