from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import Column, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.base import utc_now
from app.db.models import ProjectRule
from app.db.session import make_session_factory
from app.services.projects import project_repository
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login

from .test_isolation import RULE_BODY, SETTINGS_PATH, create_project

DEFAULTS = {
    "schema_version": 2,
    "tags": [],
    "theme": None,
    "genres": [],
    "genre_other": None,
    "target_forms": [],
    "rigour": {"logic": "medium", "setting": "medium"},
}


@pytest.fixture
async def project_id(client: AsyncClient, account_factory: AccountFactory) -> UUID:
    user = await account_factory()
    await login(client, user.email)
    return await create_project(client)


async def test_settings_defaults_round_trip_and_replacement(
    client: AsyncClient, project_id: UUID
) -> None:
    path = SETTINGS_PATH.format(project_id=project_id)
    response = await client.get(path)
    assert response.status_code == 200
    assert response.json() == DEFAULTS

    settings = {
        "schema_version": 2,
        "tags": [],
        "theme": "Invented theme",
        "genres": ["wuxia", "other"],
        "genre_other": "Invented genre",
        "target_forms": ["novel", "comic"],
        "rigour": {"logic": "low", "setting": "high"},
    }
    saved = await client.put(path, json=settings)
    assert saved.status_code == 200, saved.text
    assert saved.json() == settings
    assert (await client.get(path)).json() == settings

    replacement = {"rigour": {"setting": "low"}}
    expected = {**DEFAULTS, "rigour": {"logic": "medium", "setting": "low"}}
    assert (await client.put(path, json=replacement)).json() == expected
    assert (await client.get(path)).json() == expected


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"extra": True}, "body.extra"),
        ({"genres": ["invalid"]}, "body.genres.0"),
        ({"genres": ["wuxia", "wuxia"]}, "body.genres"),
        ({"genres": ["other"]}, "body.genre_other"),
        ({"genres": ["other"], "genre_other": " "}, "body.genre_other"),
        ({"genre_other": "Invented genre"}, "body.genre_other"),
        ({"genres": ["other"], "genre_other": "x" * 101}, "body.genre_other"),
        (
            {"genres": ["wuxia", "fantasy", "scifi", "system", "horror", "crime"]},
            "body.genres",
        ),
        ({"target_forms": ["invalid"]}, "body.target_forms.0"),
        ({"target_forms": ["film", "film"]}, "body.target_forms"),
        ({"target_forms": ["film"] * 9}, "body.target_forms"),
        ({"theme": "x" * 4001}, "body.theme"),
        ({"rigour": {"logic": "invalid"}}, "body.rigour.logic"),
        ({"rigour": {"setting": "invalid"}}, "body.rigour.setting"),
        ({"rigour": {"extra": "low"}}, "body.rigour.extra"),
        ({"schema_version": 0}, "body.schema_version"),
        ({"schema_version": 1}, "body.schema_version"),
        ({"tags": [" "]}, "body.tags.0"),
        ({"tags": ["x" * 51]}, "body.tags.0"),
        ({"tags": ["Sample"] * 21}, "body.tags"),
        ({"schema_version": True}, "body.schema_version"),
    ],
)
async def test_invalid_settings_field_paths(
    client: AsyncClient, project_id: UUID, payload: dict[str, object], field: str
) -> None:
    path = SETTINGS_PATH.format(project_id=project_id)
    response = await client.put(path, json=payload)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert field in {item["field"] for item in error["params"]["errors"]}
    assert (await client.get(path)).json() == DEFAULTS


@pytest.mark.parametrize("version", [0, 1])
async def test_legacy_settings_upgrade_is_read_only(
    client: AsyncClient,
    engine: AsyncEngine,
    account_factory: AccountFactory,
    version: int,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    project_id = await create_project(client)
    legacy = {"schema_version": version, "theme": "Invented legacy theme"}
    sessions = make_session_factory(engine)
    async with sessions.begin() as session:
        await project_repository(session, user.id).update(project_id, settings=legacy)
    path = SETTINGS_PATH.format(project_id=project_id)
    assert (await client.get(path)).json() == {**DEFAULTS, "theme": legacy["theme"]}
    async with sessions() as session:
        assert (
            await project_repository(session, user.id).get(project_id)
        ).settings == legacy


async def test_rule_crud_pagination_and_soft_delete(
    client: AsyncClient,
    engine: AsyncEngine,
    project_id: UUID,
    increasing_created_at: Callable[[Column[datetime]], None],
) -> None:
    increasing_created_at(ProjectRule.__table__.c.created_at)
    path = f"/api/projects/{project_id}/rules"
    ids = []
    for index in range(3):
        response = await client.post(
            path, json={**RULE_BODY, "text": f"Sample rule {index}"}
        )
        assert response.status_code == 201, response.text
        rule = response.json()
        assert rule["project_id"] == str(project_id)
        assert rule["applies_to"] == "setting"
        ids.append(rule["id"])

    first = await client.get(path, params={"limit": 2})
    second = await client.get(path, params={"limit": 2, "offset": 2})
    assert [rule["id"] for rule in first.json() + second.json()] == ids[::-1]

    item = f"{path}/{ids[1]}"
    updated = await client.patch(item, json={"text": "Edited rule", "applies_to": None})
    assert updated.status_code == 200, updated.text
    assert updated.json()["text"] == "Edited rule"
    assert updated.json()["applies_to"] is None
    assert updated.json()["id"] == ids[1]
    assert (await client.patch(item, json={"applies_to": "knowledge"})).json()[
        "text"
    ] == "Edited rule"
    assert (await client.delete(item)).status_code == 204
    assert [rule["id"] for rule in (await client.get(path)).json()] == [ids[2], ids[0]]
    assert (await client.patch(item, json={"text": "Hidden"})).status_code == 404
    assert (await client.delete(item)).status_code == 404
    async with engine.connect() as connection:
        table = ProjectRule.__table__
        assert (
            await connection.scalar(
                select(table.c.deleted_at).where(table.c.id == UUID(ids[1]))
            )
            is not None
        )


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"applies_to": "invalid"}, "body.applies_to"),
        ({"text": ""}, "body.text"),
        ({"text": "x" * 501}, "body.text"),
        ({"text": None}, "body.text"),
        ({"text": "x\x00y"}, "body.text"),
        ({"owner_id": str(UUID(int=1))}, "body.owner_id"),
        ({"project_id": str(UUID(int=1))}, "body.project_id"),
    ],
)
async def test_rule_validation_on_create_and_patch(
    client: AsyncClient, project_id: UUID, payload: dict[str, object], field: str
) -> None:
    path = f"/api/projects/{project_id}/rules"
    rule = (await client.post(path, json=RULE_BODY)).json()
    for response in (
        await client.post(path, json={**RULE_BODY, **payload}),
        await client.patch(f"{path}/{rule['id']}", json=payload),
    ):
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert field in {item["field"] for item in error["params"]["errors"]}


async def test_deleted_project_hides_settings_and_rules(
    client: AsyncClient, project_id: UUID
) -> None:
    project = f"/api/projects/{project_id}"
    rules = f"{project}/rules"
    rule = (await client.post(rules, json=RULE_BODY)).json()
    item = f"{rules}/{rule['id']}"
    assert (await client.delete(project)).status_code == 204

    for method, path, body in (
        ("GET", f"{project}/settings", None),
        ("PUT", f"{project}/settings", {}),
        ("GET", rules, None),
        ("POST", rules, RULE_BODY),
        ("PATCH", item, {"text": "Sample change"}),
        ("DELETE", item, None),
    ):
        response = await client.request(method, path, json=body)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


async def test_rule_cannot_be_accessed_through_another_project_of_same_owner(
    client: AsyncClient, project_id: UUID
) -> None:
    sibling = await create_project(client)
    rule = (
        await client.post(f"/api/projects/{project_id}/rules", json=RULE_BODY)
    ).json()
    sibling_rules = f"/api/projects/{sibling}/rules"
    assert (await client.get(sibling_rules)).json() == []
    item = f"{sibling_rules}/{rule['id']}"
    assert (await client.patch(item, json=RULE_BODY)).status_code == 404
    assert (await client.delete(item)).status_code == 404


async def test_database_rejects_cross_owner_project_rule(
    engine: AsyncEngine, project_id: UUID, account_factory: AccountFactory
) -> None:
    other = await account_factory()
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.execute(
                insert(ProjectRule.__table__).values(
                    id=uuid4(),
                    owner_id=other.id,
                    project_id=project_id,
                    created_at=utc_now(),
                    text="Invented rule",
                )
            )
