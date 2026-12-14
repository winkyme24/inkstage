import asyncio
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai.errors import RateLimited
from app.ai.types import ProviderCredential, TextRequest, TextResult
from app.api import projects
from app.db.models import Entity, Idea, Project, ProjectRule
from app.services.assist.runs import AssistService, RunCreate, create_run
from tests.accounts.conftest import AccountFactory
from tests.async_wait import wait_with_active_timeout
from tests.test_identities import login

from .test_adoption import item_path, make_node, outline_url
from .test_adoption_records import Configured
from .test_adoption_undo import assert_refused, detail_url, post_adoption, undo
from .test_assist import BODY, PREFIX, enqueue
from .test_assist import configured as configured
from .test_assist import project as project
from .test_enrich_cast import GAP, figure
from .test_enrich_cast import run_tool as run_figure
from .test_entities import entities as entities
from .test_isolation import REGISTRY, create_project


async def post(client: AsyncClient, url: str, **body: object) -> dict:
    response = await client.post(url, json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def delete(client: AsyncClient, url: str) -> None:
    response = await client.delete(url)
    assert response.status_code == 204, response.text


async def listing(client: AsyncClient, url: str, **filters: object) -> list[dict]:
    response = await client.get(url, params=filters)
    assert response.status_code == 200, response.text
    return response.json()


async def restore(client: AsyncClient, url: str) -> dict:
    response = await client.post(f"{url}/restore")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("model", [Project, Entity, Idea, ProjectRule])
async def test_record_trash_and_concurrent_restore(
    client: AsyncClient,
    account_factory: AccountFactory,
    model: type[Project | Entity | Idea | ProjectRule],
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    resource = REGISTRY[model]
    path = resource.collection
    if resource.parent is not None:
        path = path.format(project_id=await resource.parent(client))
    body = resource.create_body
    if model is Entity:
        body = {**body, "aliases": ["Sample alias"], "summary": "Invented details"}
    first = await post(client, path, **body)
    second = await post(client, path, **body)
    if model is Idea:
        response = await client.patch(
            f"{path}/{first['id']}", json={"status": "discarded"}
        )
        assert response.status_code == 200
    assert (await client.post(f"{path}/{first['id']}/restore")).status_code == 404

    await delete(client, f"{path}/{second['id']}")
    await delete(client, f"{path}/{first['id']}")
    [recent, older] = await listing(client, path, deleted=True)
    assert [recent["id"], older["id"]] == [first["id"], second["id"]]
    assert recent["deleted_at"] >= older["deleted_at"]
    assert await listing(client, path) == []
    assert await listing(client, path, deleted=True, limit=1) == [recent]
    assert await listing(client, path, deleted=True, offset=1, limit=1) == [older]
    if model is Idea:
        assert await listing(
            client, path, deleted=True, status="discarded", q="sample"
        ) == [recent]
        assert await listing(
            client, path, deleted=True, status="loose", tag="sample tag"
        ) == [older]
    if model is Entity:
        assert recent == {
            key: first[key] for key in ("id", "project_id", "kind", "name", "revision")
        } | {"deleted_at": recent["deleted_at"]}
        assert await listing(
            client, path, deleted=True, kind="character", q="sAMPLE aLIAS", limit=1
        ) == [recent]
        assert await listing(client, path, deleted=True, kind="item") == []

    if resource.parent is not None:
        other_project = await resource.parent(client)
        other_path = resource.collection.format(project_id=other_project)
        assert await listing(client, other_path, deleted=True) == []
        assert (
            await client.post(f"{other_path}/{first['id']}/restore")
        ).status_code == 404

    other_owner = await account_factory()
    await login(client, other_owner.email)
    other_trash = await client.get(path, params={"deleted": True})
    if model is Project:
        assert other_trash.status_code == 200 and other_trash.json() == []
    else:
        assert other_trash.status_code == 404
    restore_path = f"{path}/{first['id']}/restore"
    assert (await client.post(restore_path)).status_code == 404
    await login(client, owner.email)

    results = await asyncio.gather(client.post(restore_path), client.post(restore_path))
    assert sorted(result.status_code for result in results) == [200, 404]
    restored = next(result.json() for result in results if result.is_success)
    assert restored["id"] == first["id"]
    assert "deleted_at" not in restored
    if model is Entity:
        assert restored["summary"] == body["summary"]
        assert restored["aliases"] == body["aliases"]
    await restore(client, f"{path}/{second['id']}")
    assert await listing(client, path, deleted=True) == []
    assert (await client.post(restore_path)).status_code == 404


async def test_project_restore_only_reveals_previously_live_children(
    client: AsyncClient, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    await login(client, owner.email)
    project_id = await create_project(client)
    project_path = f"/api/projects/{project_id}"
    children = []
    for model in (Entity, Idea, ProjectRule):
        resource = REGISTRY[model]
        path = resource.collection.format(project_id=project_id)
        live = await post(client, path, **resource.create_body)
        deleted = await post(client, path, **resource.create_body)
        await delete(client, f"{path}/{deleted['id']}")
        children.append((path, live, deleted))
    node_id = await make_node(client, project_id, "Sample outline node")

    await delete(client, project_path)
    for path, _, deleted in children:
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path, params={"deleted": True})).status_code == 404
        assert (await client.post(f"{path}/{deleted['id']}/restore")).status_code == 404
    assert (await client.get(outline_url(project_id))).status_code == 404
    await restore(client, project_path)
    for path, live, deleted in children:
        assert await listing(client, path) == [live]
        [tombstone] = await listing(client, path, deleted=True)
        assert tombstone["id"] == deleted["id"]
    assert (await client.get(f"{outline_url(project_id)}/{node_id}")).status_code == 200


@pytest.mark.parametrize("failed_delete", [False, True])
async def test_project_restore_does_not_revive_a_pending_assist_run(
    client: AsyncClient,
    configured: Configured,
    monkeypatch: pytest.MonkeyPatch,
    failed_delete: bool,
) -> None:
    owner, project_id, fake, ai = configured
    await post(
        client,
        "/api/me/credentials",
        provider="anthropic",
        label="Fallback sample",
        key="invented-fallback",
        tier_models={"text.strong": "sample", "text.fast": "sample"},
        priority=5,
    )
    original_generate = fake.generate_text
    attempts = 0

    async def generate(
        request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        nonlocal attempts
        attempts += 1
        result = await original_generate(request, credential)
        if attempts == 1:
            credential.usage = result.usage
            raise RateLimited()
        return result

    monkeypatch.setattr(fake, "generate_text", generate)
    if failed_delete:
        interrupt = projects.interrupt_project_runs

        def reject_commit(_: Session) -> None:
            raise RuntimeError("Test rolls back project deletion")

        async def interrupt_then_rollback(
            session: AsyncSession, owner_id: UUID, identifier: UUID
        ) -> list[UUID]:
            interrupted = await interrupt(session, owner_id, identifier)
            event.listen(
                session.sync_session, "before_commit", reject_commit, once=True
            )
            return interrupted

        monkeypatch.setattr(projects, "interrupt_project_runs", interrupt_then_rollback)
    finished = asyncio.Event()
    original_finish = AssistService.finish

    async def observe_finish(service: AssistService, *args, **kwargs) -> None:
        await original_finish(service, *args, **kwargs)
        finished.set()

    monkeypatch.setattr(AssistService, "finish", observe_finish)
    fake.release.clear()
    run = await enqueue(client, project_id)
    try:
        await wait_with_active_timeout(fake.started.wait(), 10)
        async with ai.meter.write.begin() as session:
            queued = await create_run(
                session, owner, project_id, RunCreate.model_validate(BODY)
            )
        project_path = f"/api/projects/{project_id}"
        run_path = f"{PREFIX.format(project_id=project_id)}/{run['id']}"
        if failed_delete:
            response = await client.delete(project_path)
            assert response.status_code == 500, response.text
            assert (await client.get(run_path)).json()["status"] == "running"
        else:
            await delete(client, project_path)
            assert (await client.get(run_path)).status_code == 404
            # The fake provider is still blocked, so this requires actual cancellation.
            await wait_with_active_timeout(finished.wait(), 10)
            await restore(client, project_path)
    finally:
        fake.release.set()
    await wait_with_active_timeout(finished.wait(), 10)
    reply = await client.get(run_path)
    assert reply.status_code == 200
    if failed_delete:
        assert reply.json()["status"] == "succeeded"
        detail = await client.get(f"/api/me/usage/actions/{run['action_id']}")
        assert [call["status"] for call in detail.json()["calls"]] == ["error", "ok"]
        return
    assert reply.json()["status"] == "interrupted"
    assert reply.json()["items"] == []
    detail = await client.get(f"/api/me/usage/actions/{run['action_id']}")
    [call] = detail.json()["calls"]
    assert attempts == 1
    assert call["status"] == "aborted"
    assert call["cost_usd"] is None and not call["usage_reported"]

    await AssistService(ai, fake.app.state.runner).execute(owner, project_id, queued.id)
    pending = await client.get(f"{PREFIX.format(project_id=project_id)}/{queued.id}")
    assert pending.json()["status"] == "interrupted"
    pending_usage = await client.get(f"/api/me/usage/actions/{queued.action_id}")
    assert pending_usage.json()["calls"] == []


async def test_place_restore_checks_cycle_and_keeps_history_and_missing_links(
    client: AsyncClient, entities: str
) -> None:
    first = await post(client, entities, kind="place", name="First place")
    second = await post(
        client,
        entities,
        kind="place",
        name="Second place",
        data={"parent_place_id": first["id"]},
    )
    third = await post(
        client,
        entities,
        kind="place",
        name="Third place",
        data={"parent_place_id": second["id"]},
    )
    first_path = f"{entities}/{first['id']}"
    second_path = f"{entities}/{second['id']}"
    await delete(client, second_path)
    changed = await client.patch(
        first_path, json={"revision": 1, "data": {"parent_place_id": third["id"]}}
    )
    assert changed.status_code == 200, changed.text
    cycle = await client.post(f"{second_path}/restore")
    assert cycle.status_code == 422
    assert cycle.json()["error"]["params"]["errors"] == [
        {"field": "body.data.parent_place_id", "type": "reference_cycle"}
    ]
    assert (await client.get(second_path)).status_code == 404
    [tombstone] = await listing(client, entities, deleted=True)
    assert tombstone["id"] == second["id"] and tombstone["revision"] == 1

    await delete(client, first_path)
    revived = await restore(client, second_path)
    assert revived["data"]["parent_place"] == {"id": first["id"], "missing": True}
    assert revived["revision"] == 2
    assert [
        row["revision"] for row in await listing(client, f"{second_path}/revisions")
    ] == [2, 1]
    snapshot = (await client.get(f"{second_path}/revisions/2")).json()["snapshot"]
    assert snapshot["data"] == revived["data"]
    assert (await client.post(f"{first_path}/restore")).status_code == 422


@pytest.mark.parametrize("case", ["removed", "edited", "referenced"])
async def test_card_restore_respects_adoption_undo(
    client: AsyncClient, configured: Configured, case: str
) -> None:
    _, project_id, _, _ = configured
    path = f"/api/projects/{project_id}/entities"
    left = await make_node(client, project_id, "Left")
    right = await make_node(client, project_id, "Right")
    run_path, run = await run_figure(
        client,
        configured,
        [GAP, figure("First"), figure("Second"), figure("Third")],
        {"after_id": left, "before_id": right},
    )
    item = run["items"][1]
    adopted = await post_adoption(
        client,
        item_path(run_path, item),
        cards=item["content"]["cards"],
        nodes=[{"title": "Uses card", "entity_ids": ["new:0"]}],
    )
    [card_id] = adopted["entity_ids"]
    card = f"{path}/{card_id}"
    target = detail_url(project_id, adopted)
    if case == "removed":
        report = await undo(client, target)
        assert report["removed_entity_ids"] == [card_id]
        assert await listing(client, path, deleted=True) == []
        assert (await client.post(f"{card}/restore")).status_code == 404
        manual = await post(client, path, name="Manual card", kind="character")
        await delete(client, f"{path}/{manual['id']}")
        assert [
            row["id"] for row in await listing(client, path, deleted=True, limit=1)
        ] == [manual["id"]]
        return

    if case == "edited":
        await delete(client, card)
        [tombstone] = await listing(client, path, deleted=True)
        assert tombstone["id"] == card_id
        assert (await restore(client, card))["revision"] == 2
    else:
        item_card = await post(
            client,
            path,
            kind="item",
            name="Sample item",
            data={"initial_holder_id": card_id},
        )
        item_url = f"{path}/{item_card['id']}"
        await delete(client, item_url)
        assert (await client.get(target)).json()["preview"]["complete"]
        assert (await restore(client, item_url))["revision"] == 2
    await assert_refused(
        client, target, {"id": card_id, "kind": "card", "reason": case}
    )
    report = await undo(client, target, keep=True)
    assert report["removed_entity_ids"] == []
    assert (await client.get(card)).status_code == 200
