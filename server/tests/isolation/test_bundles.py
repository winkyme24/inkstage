import copy
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI

from app.core.permissions import Role
from app.db.models import Entity, EntityRevision, Idea, OutlineNode, ProjectRule
from app.services.bundle_data import MAX_BUNDLE_BYTES
from app.services.bundle_import import parse_bundle
from app.services.projects import ProjectChildRepository, project_writer
from tests.test_identities import download as ticketed_download
from tests.test_identities import login

from .test_assist import ANSWER, PREFIX, enqueue, option, terminal
from .test_assist import configured as configured
from .test_isolation import create_project

IMPORT = "/api/projects/import"


def project_path(project_id: UUID | str) -> str:
    return f"/api/projects/{project_id}"


def empty_bundle() -> dict:
    return {
        "format": "inkstage.bundle",
        "format_version": 1,
        "project": {"name": "Portable story", "writing_language": "zh-Hans"},
    }


async def add(client, url, **data):
    response = await client.post(url, json=data)
    assert response.status_code == 201, response.text
    return response.json()


async def download(client, project_id, format="bundle", **params):
    response = await ticketed_download(
        client, f"{project_path(project_id)}/export", {"format": format, **params}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"].startswith("attachment;")
    return response


def normalize(bundle):
    bundle = copy.deepcopy(bundle)
    bundle.pop("exported_at")
    entity_order = {
        entity["id"]: index for index, entity in enumerate(bundle["entities"])
    }
    bundle["entity_revisions"].sort(
        key=lambda revision: (entity_order[revision["entity_id"]], revision["revision"])
    )
    if bundle["outline_nodes"]:
        for index, node in enumerate(bundle["outline_nodes"]):
            if node["position"] is not None:
                node["position"] = index + 1
    local_ids = {}
    for group in ("rules", "entities", "entity_revisions", "outline_nodes", "ideas"):
        for index, record in enumerate(bundle[group]):
            local_ids[record["id"]] = f"{group}:{index}"

    def rewrite(value):
        if isinstance(value, str):
            return local_ids.get(value, value)
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        if isinstance(value, dict):
            return {key: rewrite(item) for key, item in value.items()}
        return value

    return rewrite(bundle), set(local_ids)


async def test_bundle_export_reports_import_limits(
    client, account_factory, monkeypatch
):
    owner = await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    path = project_path(project)
    await add(client, f"{path}/rules", text="Sample rule", applies_to="logic")
    await add(client, f"{path}/entities", kind="character", name="Sample card")
    await add(client, f"{path}/outline/nodes", title="示例节点")
    await add(client, f"{path}/ideas", text="Sample idea")

    exported_at = datetime.now(UTC)
    monkeypatch.setattr("app.services.bundle_export.utc_now", lambda: exported_at)
    original = await download(client, project, history=True)
    groups = ("rules", "entities", "entity_revisions", "outline_nodes", "ideas")
    assert all(len(original.json()[field]) == 1 for field in groups)
    assert len(original.text) < len(original.content)
    limits = dict.fromkeys(groups, 1)
    monkeypatch.setattr("app.api.bundles.BUNDLE_LIST_LIMITS", limits)
    monkeypatch.setattr("app.api.bundles.MAX_BUNDLE_BYTES", len(original.content))

    at_limit = await download(client, project, history=True)
    assert "Inkstage-Import-Exceeds" not in at_limit.headers
    assert at_limit.content == original.content

    monkeypatch.setattr("app.api.bundles.MAX_BUNDLE_BYTES", len(original.content) - 1)
    oversized = await download(client, project, history=True)
    assert oversized.headers["Inkstage-Import-Exceeds"] == "bytes"
    assert oversized.content == original.content

    limits.update(dict.fromkeys(groups, 0))
    oversized = await download(client, project, history=True)
    assert oversized.headers["Inkstage-Import-Exceeds"] == ",".join(("bytes", *groups))
    assert oversized.content == original.content
    markdown_export = await download(client, project, format="markdown")
    assert "Inkstage-Import-Exceeds" not in markdown_export.headers


async def test_round_trip_with_history_across_owners(
    client,
    account_factory,
    app: FastAPI,
    caplog,
):
    caplog.set_level("DEBUG")
    owner = await account_factory()
    await login(client, owner.email)
    project = await create_project(client)
    path = project_path(project)
    settings = {
        "schema_version": 2,
        "tags": [" River ", "river", "新篇"],
        "theme": "Invented private theme",
    }
    response = await client.put(f"{path}/settings", json=settings)
    assert response.status_code == 200, response.text
    assert response.json()["tags"] == ["River", "新篇"]
    await add(client, f"{path}/rules", text="Invented private rule", applies_to="logic")
    entities = f"{path}/entities"
    person = await add(client, entities, kind="character", name="Sample character")
    group = await add(client, entities, kind="faction", name="Sample faction")
    region = await add(client, entities, kind="place", name="Sample region")
    await add(
        client,
        entities,
        kind="place",
        name="Sample house",
        data={"parent_place_id": region["id"]},
    )
    await add(
        client,
        entities,
        kind="item",
        name="Sample object",
        data={"initial_holder_id": group["id"]},
    )
    await add(
        client,
        entities,
        kind="lore",
        name="Sample lore",
        provenance="invented",
        secret=True,
        sources=[{"title": "Sample source", "url": "https://example.test/card"}],
    )
    other = await add(
        client,
        entities,
        kind="character",
        name="Sample companion",
        data={
            "relations": [{"entity_id": person["id"], "label": "Sample return link"}],
        },
    )
    edited = await client.patch(
        f"{entities}/{person['id']}",
        json={
            "revision": 1,
            "name": "Sample character revised",
            "note": "Invented revision note",
            "data": {
                "relations": [
                    {"entity_id": other["id"], "label": "Sample forward link"}
                ]
            },
        },
    )
    assert edited.status_code == 200, edited.text
    nodes = f"{path}/outline/nodes"
    root = await add(client, nodes, title="Sample root", pinned=True, state="fixed")
    child = await add(
        client,
        nodes,
        title="Sample child",
        purpose="Sample purpose",
        body="Invented manuscript text",
        parent_id=root["id"],
        entity_ids=[person["id"], group["id"]],
    )
    await add(client, nodes, title="Sample unplaced first", unplaced=True)
    await add(client, nodes, title="Sample unplaced second", unplaced=True)
    response = await client.patch(
        f"{nodes}/{child['id']}",
        json={"title": "Sample child revised", "revision": child["revision"]},
    )
    assert response.json()["revision"] == 2
    idea = await add(
        client, f"{path}/ideas", text="Invented private idea", tags=["Sample tag"]
    )
    response = await client.patch(
        f"{path}/ideas/{idea['id']}", json={"status": "discarded"}
    )
    assert response.status_code == 200
    archived = await add(client, entities, kind="character", name="DELETED CARD MARKER")
    assert (await client.delete(f"{entities}/{archived['id']}")).status_code == 204

    raw = await download(client, project, history=True)
    source = raw.json()
    assert "DELETED CARD MARKER" not in raw.text
    assert all(
        "revision" not in node and "origin_item_id" not in node
        for node in source["outline_nodes"]
    )
    assert "verification" not in source["ideas"][0]
    importer = await account_factory()
    client.cookies.clear()
    await login(client, importer.email)
    result = await add(client, IMPORT, **source)
    assert result["project_id"] != str(project) and result["dropped_references"] == []
    assert result["counts"] == {
        "entities": 7,
        "entity_revisions": 8,
        "outline_nodes": 4,
        "ideas": 1,
        "rules": 1,
        "scenes": 0,
        "scene_versions": 0,
        "scene_drafts": 0,
        "scene_adaptations": 0,
        "output_layouts": 0,
    }
    target_id = UUID(result["project_id"])
    target = (await download(client, target_id, history=True)).json()
    original, old_ids = normalize(source)
    imported, new_ids = normalize(target)
    assert original == imported
    assert old_ids.isdisjoint(new_ids)
    assert (await client.get(path)).status_code == 404

    for model, expected in (
        (Entity, 7),
        (EntityRevision, 8),
        (OutlineNode, 4),
        (Idea, 1),
        (ProjectRule, 1),
    ):
        async with project_writer(
            app.state.write_session_factory, importer.id, target_id
        ) as (session, project_row):
            rows = await ProjectChildRepository(
                session, model, project_row, model.project_id == target_id
            ).list(limit=None)
            assert len(rows) == expected and all(
                row.owner_id == importer.id for row in rows
            )
            if model is OutlineNode:
                assert all(
                    row.revision == 1 and row.origin_item_id is None for row in rows
                )

    card = next(
        card
        for card in target["entities"]
        if card["name"] == "Sample character revised"
    )
    restored = await client.post(
        f"{project_path(target_id)}/entities/{card['id']}/revisions/1/restore",
        json={"revision": 2},
    )
    assert restored.status_code == 200, restored.text
    assert (
        restored.json()["revision"] == 3
        and restored.json()["name"] == "Sample character"
    )
    for private_text in (
        "Invented private theme",
        "Invented private rule",
        "Invented manuscript text",
        "Invented revision note",
    ):
        assert private_text not in caplog.text


async def test_subset_scopes_drop_external_references_and_localize_markdown(
    configured,
    client,
):
    _, project, _, _ = configured
    path = project_path(project)
    entity_path = f"{path}/entities"
    other = await add(
        client, entity_path, kind="faction", name="Sample outside faction"
    )
    person = await add(
        client,
        entity_path,
        kind="character",
        name="Sample selected card",
        data={"relations": [{"entity_id": other["id"], "label": "Sample link"}]},
    )
    nodes = f"{path}/outline/nodes"
    parent = await add(client, nodes, title="Sample parent")
    root = await add(
        client,
        nodes,
        title="Sample subtree",
        parent_id=parent["id"],
        state="fixed",
        pinned=True,
        entity_ids=[person["id"]],
    )
    await add(client, nodes, title="Sample nested", parent_id=root["id"])
    tombstone = await add(
        client, entity_path, kind="place", name="DELETED PLACE MARKER"
    )
    await add(
        client,
        nodes,
        title="Sample unplaced",
        unplaced=True,
        entity_ids=[tombstone["id"]],
    )
    assert (await client.delete(f"{entity_path}/{tombstone['id']}")).status_code == 204

    md = (await download(client, project, "markdown")).text
    assert (
        md.index("### Sample parent")
        < md.index("#### Sample subtree")
        < md.index("##### Sample nested")
    )
    assert "Fixed · Pinned" in md and "## Unplaced" in md
    assert "Sample outside faction" in md and "[Missing]" in md
    assert "DELETED PLACE MARKER" not in md
    assert (
        await client.put("/api/local/settings/locale", json={"locale": "zh-CN"})
    ).status_code == 204
    localized = (
        await download(client, project, "markdown", scope="node", node_id=root["id"])
    ).text
    assert "## 脉络" in localized and "已定 · 已钉选" in localized
    assert "Sample parent" not in localized and "## 未安放" not in localized

    for scope, params in [
        ("node", {"node_id": root["id"]}),
        ("entities", {"entity_id": [person["id"], person["id"]]}),
    ]:
        exported = (await download(client, project, scope=scope, **params)).json()
        assert [entry["id"] for entry in exported["entities"]] == [person["id"]]
        assert (
            "settings" not in exported and exported["rules"] == exported["ideas"] == []
        )
        assert "entity_revisions" not in exported
        if scope == "node":
            assert exported["outline_nodes"][0]["parent_id"] is None
        else:
            assert not exported["outline_nodes"]
        imported = await client.post(IMPORT, params={"name": "New name"}, json=exported)
        assert imported.status_code == 201, imported.text
        data = imported.json()
        assert data["dropped_references"] == [
            {
                "record": person["id"],
                "field": "data.relations.0.entity_id",
                "target": other["id"],
            }
        ]
        created = (await download(client, data["project_id"], history=True)).json()
        assert created["project"]["name"] == "New name"
        assert created["entities"][0]["data"]["relations"] == []
        assert [entry["revision"] for entry in created["entity_revisions"]] == [1]
        if scope == "node":
            new_root, new_child = created["outline_nodes"]
            assert (
                new_root["parent_id"] is None
                and new_child["parent_id"] == new_root["id"]
            )
            assert new_root["entity_ids"] == [created["entities"][0]["id"]]


async def test_markdown_keeps_plain_punctuation_and_long_field_paragraphs(
    configured, client
):
    _, project, _, _ = configured
    path = project_path(project)
    assert (
        await client.put(
            f"{path}/settings",
            json={"schema_version": 2, "theme": "Theme start.\n\nTheme end."},
        )
    ).status_code == 200
    await add(
        client,
        f"{path}/outline/nodes",
        title="第1.章",
        purpose="Purpose start.\n\nPurpose end.",
        body="Body start.\n\n1. A numbered line\n2) Another numbered line",
    )
    await add(client, f"{path}/outline/nodes", title="# Heading\ncontinued")
    await add(
        client,
        f"{path}/entities",
        kind="character",
        name="Sample (name)",
        summary="Summary start.\n\nSummary end.",
        data={
            "persona": {"background": "Background start.\n\nBackground end."},
            "true_self": {"motive": "Motive start.\n\nMotive end."},
            "extra_fields": {"Note": "Extra start.\n\nExtra end."},
        },
    )
    await add(
        client,
        f"{path}/ideas",
        text="First paragraph (注).\n\n*star* [text]\n+ a plus\n> a quote",
        tags=["Sample-tag"],
    )

    md = (await download(client, project, "markdown")).text
    assert "### 第1.章\n" in md
    assert "### \\# Heading continued\n" in md
    assert "### Sample (name)\n" in md
    assert "- **Theme** · Theme start.\n\n  Theme end.\n" in md
    assert "- **Purpose** · Purpose start.\n\n  Purpose end.\n" in md
    assert "- **Body** · Body start.\n\n  1\\. A numbered line\n  2\\) Another" in md
    assert "- **Summary** · Summary start.\n\n  Summary end.\n" in md
    assert "  - **Background** · Background start.\n\n    Background end.\n" in md
    assert "  - **Motive** · Motive start.\n\n    Motive end.\n" in md
    assert "- **Note** · Extra start.\n\n  Extra end.\n" in md
    assert (
        "- [Loose] First paragraph (注).\n\n  \\*star\\* \\[text]\n  \\+ a plus\n"
        "  \\> a quote · **Tags** · Sample-tag\n" in md
    )


async def test_exports_omit_operational_data_and_enforce_scope_ownership(
    client,
    configured,
    account_factory,
):
    owner, project, fake, ai = configured
    path = project_path(project)
    card = await add(
        client, f"{path}/entities", kind="character", name="Public sample card"
    )
    node = await add(client, f"{path}/outline/nodes", title="Public sample node")
    idea = await add(client, f"{path}/ideas", text="Public sample idea")
    async with project_writer(ai.meter.write, owner, project) as (session, row):
        await ProjectChildRepository(
            session, Idea, row, Idea.deleted_at.is_(None)
        ).update(UUID(idea["id"]), verification={"marker": "INTERNAL IDEA VERDICT"})
    assert (
        await client.post(
            "/api/me/credentials",
            json={
                "provider": "openai",
                "label": "PRIVATE CREDENTIAL LABEL",
                "key": "invented-key-wxyz",
            },
        )
    ).status_code == 201
    fake.response = json.dumps(
        {"items": [ANSWER, option("Sample one"), option("Sample two"), option("Third")]}
    )
    run = await enqueue(
        client,
        project,
        anchor={"node_id": node["id"]},
        input={"question": "Invented question", "want_options": True},
    )
    run_path = f"{PREFIX.format(project_id=project)}/{run['id']}"
    detail = await terminal(client, run_path)
    assert detail["status"] == "succeeded" and detail["manifest"]["steps"]
    item = detail["items"][1]
    adopted = await add(
        client,
        f"{run_path}/items/{item['id']}/adopt",
        nodes=[{"title": "Sample adopted node"}],
    )
    assert adopted["nodes"][0]["origin_item_id"] == item["id"]
    owner_cookies = dict(client.cookies)
    other = await account_factory(Role.ADMIN)
    client.cookies.clear()
    await login(client, other.email)
    other_project = await create_project(client)
    other_path = project_path(other_project)
    foreign_node = await add(
        client, f"{other_path}/outline/nodes", title="FOREIGN MANUSCRIPT MARKER"
    )
    foreign_entity = await add(
        client, f"{other_path}/entities", kind="character", name="FOREIGN ENTITY MARKER"
    )
    foreign = await client.get(f"{path}/export", params={"format": "bundle"})
    assert foreign.status_code == 404
    ticket = await client.post(f"{path}/export/ticket", json={"query": "format=bundle"})
    assert ticket.status_code == 404
    client.cookies.clear()
    client.cookies.update(owner_cookies)
    for selector in (
        {"scope": "node", "node_id": foreign_node["id"]},
        {"scope": "entities", "entity_id": [card["id"], foreign_entity["id"]]},
    ):
        response = await ticketed_download(
            client, f"{path}/export", {"format": "bundle", **selector}
        )
        assert response.status_code == 404
    forbidden = [
        "PRIVATE CREDENTIAL LABEL",
        "wxyz",
        "INTERNAL IDEA VERDICT",
        "FOREIGN MANUSCRIPT MARKER",
        "FOREIGN ENTITY MARKER",
        str(owner),
        detail["id"],
        item["id"],
        detail["action_id"],
        detail["manifest"]["steps"][0]["call_id"],
        "owner_id",
        "project_id",
        "_nusd",
        "model_calls",
        "assist_runs",
        "verification",
        "audit_log",
        "credential_id",
        "origin_item_id",
    ]
    for format in ("markdown", "bundle"):
        for selector in (
            {},
            {"scope": "node", "node_id": node["id"]},
            {"scope": "entities", "entity_id": card["id"]},
        ):
            response = await download(client, project, format, history=True, **selector)
            assert all(marker not in response.text for marker in forbidden)
    client.cookies.clear()
    assert (await client.post(IMPORT, json=empty_bundle())).status_code == 401


def node(identifier, parent=None, position=1):
    return {
        "id": identifier,
        "parent_id": parent,
        "position": position,
        "title": "Sample beat",
    }


@pytest.mark.parametrize(
    ("group", "limit"),
    [
        ("rules", 200),
        ("entities", 5_000),
        ("entity_revisions", 20_000),
        ("outline_nodes", 5_000),
        ("ideas", 5_000),
    ],
)
async def test_import_record_count_limits(configured, client, group, limit):
    entity = {"kind": "lore", "name": "Sample card"}
    entity_id = str(uuid4())
    records = {
        "rules": {"text": "Sample rule"},
        "entities": entity,
        "entity_revisions": {"entity_id": entity_id, "snapshot": entity},
        "outline_nodes": {"title": "Sample node"},
        "ideas": {"text": "Sample idea"},
    }
    payload = empty_bundle()
    if group == "entity_revisions":
        payload["entities"] = [{"id": entity_id, **entity}]
    rows = []
    for index in range(1, limit + 2):
        row = {"id": str(UUID(int=index)), **records[group]}
        if group == "entity_revisions":
            row["revision"] = index
        rows.append(row)

    payload[group] = rows[:-1]
    # Check the API's parser directly to keep the boundary test cheap.
    parsed = parse_bundle(json.dumps(payload).encode())
    assert len(getattr(parsed, group)) == limit

    payload[group] = rows
    before = (await client.get("/api/projects")).json()
    response = await client.post(IMPORT, json=payload)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["params"]["errors"] == [{"field": f"body.{group}", "type": "too_long"}]
    assert (await client.get("/api/projects")).json() == before


async def test_bundle_validation_and_transactional_rollback(configured, client):
    marker = "UNSAFE KEY MUST NOT ECHO"
    ids = [str(uuid4()) for _ in range(5)]
    valid_entity = {"id": ids[0], "kind": "place", "name": "Sample place"}
    invalid_relation = {
        "id": ids[1],
        "kind": "character",
        "name": "Sample author",
        "data": {
            "relations": [{"entity_id": ids[0], "label": "Sample relation"}],
        },
    }
    cases = [
        ({"outline_nodes": [{**node(ids[0]), marker: 1}]}, "body.outline_nodes.0"),
        (
            {"outline_nodes": [{**node(ids[0]), "body": "x" * 4001}]},
            "body.outline_nodes.0.body",
        ),
        (
            {"outline_nodes": [node(ids[0], ids[1]), node(ids[1], ids[0])]},
            "body.outline_nodes.0.parent_id",
        ),
        (
            {
                "outline_nodes": [
                    node(i, ids[n - 1] if n else None) for n, i in enumerate(ids)
                ]
            },
            "body.outline_nodes.4.parent_id",
        ),
        (
            {"outline_nodes": [node(ids[0], ids[1], position=None), node(ids[1])]},
            "body.outline_nodes.0.parent_id",
        ),
        ({"outline_nodes": [node(ids[0]), node(ids[0])]}, "body.outline_nodes.1.id"),
        ({"entities": [{**valid_entity, "kind": "unknown"}]}, "body.entities.0.kind"),
        (
            {"entities": [valid_entity, invalid_relation]},
            "body.entities.1.data.relations.0.entity_id",
        ),
        (
            {"entities": [{**valid_entity, "data": {marker: "Sample"}}]},
            "body.entities.0.data",
        ),
        (
            {"entities": [{**valid_entity, "data": {"parent_place_id": ids[0]}}]},
            "body.entities.0.data.parent_place_id",
        ),
    ]
    before = (await client.get("/api/projects")).json()
    for overrides, path in cases:
        response = await client.post(IMPORT, json={**empty_bundle(), **overrides})
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert path in [entry["field"] for entry in error["params"]["errors"]]
        assert marker not in response.text
        assert (await client.get("/api/projects")).json() == before

    response = await client.post(
        IMPORT,
        json={
            **empty_bundle(),
            "outline_nodes": [node(ids[0], ids[1])],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["dropped_references"] == [
        {"record": ids[0], "field": "parent_id", "target": ids[1]}
    ]


async def test_refuses_new_version_and_large_bodies_before_parse(
    configured, client, monkeypatch
):
    response = await client.post(IMPORT, json={**empty_bundle(), "format_version": 4})
    assert (
        response.status_code == 422
        and response.json()["error"]["code"] == "import.unsupported_version"
    )
    assert response.json()["error"]["params"] == {"supported": 3}
    response = await client.post(
        IMPORT, headers={"Content-Length": str(MAX_BUNDLE_BYTES + 1)}, content=b"{"
    )
    assert (
        response.status_code == 413
        and response.json()["error"]["code"] == "import.too_large"
    )

    monkeypatch.setattr("app.api.bundles.MAX_BUNDLE_BYTES", 12)

    async def chunks():
        yield b"bad json"
        yield b"bad json"

    response = await client.post(IMPORT, content=chunks())
    assert (
        response.status_code == 413
        and response.json()["error"]["code"] == "import.too_large"
    )


async def test_import_rejects_creation_dates_outside_range(configured, client):
    before = (await client.get("/api/projects")).json()
    for value in (
        "0001-01-01T00:00:00+14:00",
        "9999-12-31T23:59:59-14:00",
        "1970-01-01T00:59:59+01:00",
        (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    ):
        response = await client.post(
            IMPORT,
            json={
                **empty_bundle(),
                "ideas": [{"id": str(uuid4()), "text": "Sample", "created_at": value}],
            },
        )
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "validation_failed"
        assert error["params"]["errors"] == [
            {"field": "body.ideas.0.created_at", "type": "value_error"}
        ]
        assert (await client.get("/api/projects")).json() == before


async def test_import_accepts_epoch_and_past_creation_dates(configured, client):
    dates = (
        "1970-01-01T00:00:00Z",
        "1969-12-31T23:00:00-01:00",
        "2000-01-01T00:00:00Z",
    )
    reply = await add(
        client,
        IMPORT,
        **empty_bundle(),
        ideas=[
            {"id": str(uuid4()), "text": f"Sample {index}", "created_at": value}
            for index, value in enumerate(dates)
        ],
    )
    data = (await download(client, reply["project_id"])).json()
    assert {row["text"]: row["created_at"] for row in data["ideas"]} == {
        "Sample 0": dates[0],
        "Sample 1": dates[0],
        "Sample 2": dates[2],
    }


async def test_unplaced_order_survives_equal_creation_dates(configured, client):
    created_at = "2026-01-02T00:00:00Z"
    originals = [
        {**node(str(uuid4()), position=None), "title": title, "created_at": created_at}
        for title in ("Top unplaced beat", "Next unplaced beat")
    ]
    reply = await add(client, IMPORT, **{**empty_bundle(), "outline_nodes": originals})
    data = (await download(client, reply["project_id"])).json()
    assert [row["title"] for row in data["outline_nodes"]] == [
        row["title"] for row in originals
    ]
    assert {row["created_at"] for row in data["outline_nodes"]} == {created_at}
