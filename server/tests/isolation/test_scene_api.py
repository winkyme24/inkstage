from uuid import UUID

from sqlalchemy import event

from app.core.user_text import STORED_TEXT
from app.services.scene_data import ScenePlan, VersionText
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from tests.isolation.test_adoption import make_node
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_isolation import SCENE_ROUTES, SCENES_PATH, create_project
from tests.isolation.test_scenes import generated, start_run, writer
from tests.test_identities import download, login


def path(project_id):
    return SCENES_PATH.format(project_id=project_id)


async def send(client, method, url, *, status=200, **options):
    response = await client.request(method, url, **options)
    assert response.status_code == status, response.text
    return response.json() if response.content else None


async def make_scene(client, project_id, title="Example", *, placed=False):
    return await send(
        client,
        "POST",
        path(project_id),
        status=201,
        json={"title": title, "placement": {"placed": placed}},
    )


async def test_scene_list_counts_chosen_characters_in_one_query(
    app, client, configured
):
    project = configured[1]

    async def choose(text):
        scene = await make_scene(client, project)
        url = f"{path(project)}/{scene['id']}"
        await send(client, "PUT", f"{url}/draft", json={"revision": 0, "text": text})
        result = await send(client, "PUT", f"{url}/chosen", json={"draft_revision": 1})
        assert result["chosen_char_count"] == len(text)
        return scene["id"]

    async def list_and_count():
        queries = []

        def record_query(
            _conn, _cursor, statement, _parameters, _context, _executemany
        ):
            if "FROM scene_versions" in statement:
                queries.append(statement)

        bind = app.state.session_factory.kw["bind"].sync_engine
        event.listen(bind, "before_cursor_execute", record_query)
        try:
            scenes = await send(client, "GET", path(project))
        finally:
            event.remove(bind, "before_cursor_execute", record_query)
        assert len(queries) == 1
        return {scene["id"]: scene["chosen_char_count"] for scene in scenes}

    first = await choose("纸舟🌙")
    assert await list_and_count() == {first: 3}
    unchosen = (await make_scene(client, project))["id"]
    second = await choose("Rain")
    assert await list_and_count() == {first: 3, unchosen: None, second: 4}


async def test_scene_drafts_conflicts_choices_and_erase(client, configured, caplog):
    caplog.set_level("DEBUG")
    project = configured[1]
    outline = f"/api/projects/{project}/outline/nodes"
    node_id = await make_node(client, project, "Example node")
    scene = await send(
        client, "POST", path(project), status=201, json={"node_id": node_id}
    )
    scene_id = scene["id"]
    url = f"{path(project)}/{scene_id}"
    [branch] = (await send(client, "GET", outline))["tree"]
    assert branch["scene_ids"] == [scene_id]
    assert (await send(client, "GET", f"{outline}/{node_id}"))["scene_ids"] == [
        scene_id
    ]
    assert scene["outline_node_ids"] == [node_id]
    assert (
        await send(client, "PATCH", url, json={"revision": 1, "title": "New name"})
    )["revision"] == 2
    assert (await send(client, "GET", url))["outline_node_ids"] == [node_id]

    draft = f"{url}/draft"
    archive = f"{url}/versions"
    assert (await send(client, "GET", draft))["revision"] == 0
    await send(client, "PUT", draft, json={"revision": 0, "text": "Shared beginning"})
    saved = await send(client, "POST", archive, status=201, json={"draft_revision": 1})
    assert saved["saved_as"] == "kept"
    await send(client, "PUT", draft, json={"revision": 1, "text": "First window prose"})
    conflict = await send(
        client,
        "PUT",
        draft,
        status=409,
        json={"revision": 1, "text": "Second window prose"},
    )
    assert conflict["error"]["params"] == {"current_revision": 2}
    archived = await send(
        client,
        "POST",
        archive,
        status=201,
        json={
            "draft_revision": 2,
            "text": "Second window prose",
        },
    )
    assert archived["saved_as"] == "conflict"
    assert (await send(client, "GET", f"{archive}/{archived['id']}"))["content"][
        "text"
    ] == "Second window prose"
    assert (await send(client, "GET", draft))["text"] == "First window prose"
    result = await send(
        client,
        "POST",
        f"{draft}/replace",
        json={
            "revision": 2,
            "text": "Third window prose",
            "resolve_conflict": True,
        },
    )
    assert result["revision"] == 3
    archived_first = result["archived_version_id"]
    assert (await send(client, "GET", f"{archive}/{archived_first}"))["content"][
        "text"
    ] == "First window prose"
    for method, suffix, body in (
        ("POST", "/draft/replace", {"revision": 2, "version_id": saved["id"]}),
        ("POST", "/versions", {"draft_revision": 2}),
        ("PUT", "/chosen", {"draft_revision": 2}),
    ):
        assert (await send(client, method, f"{url}{suffix}", status=409, json=body))[
            "error"
        ]["code"] == "revision_conflict"

    chosen = await send(client, "PUT", f"{url}/chosen", json={"draft_revision": 3})
    choice_id = chosen["chosen_version_id"]
    assert chosen["revision"] == 2 and not chosen["draft_differs"]
    assert (
        await send(
            client,
            "PATCH",
            f"{archive}/{choice_id}",
            json={"note": "Example note", "expected_note": None},
        )
    )["note"] == "Example note"
    await send(
        client, "PUT", draft, json={"revision": 3, "text": "Polished draft prose"}
    )
    [summary] = await send(client, "GET", path(project))
    assert summary["draft_differs"]
    history = await send(client, "GET", archive)
    assert all(not (row.keys() & {"content", "text", "manifest"}) for row in history)
    await send(
        client,
        "POST",
        f"{draft}/replace",
        json={"revision": 4, "version_id": choice_id},
    )
    assert not (await send(client, "GET", url))["draft_differs"]
    assert await send(client, "DELETE", url, params={"revision": 2}) == {
        "layout_changes": []
    }
    await send(client, "GET", url, status=404)
    assert (await send(client, "GET", url, params={"deleted": True}))["revision"] == 3
    assert (await send(client, "GET", f"{outline}/{node_id}"))["scene_ids"] == []
    assert await send(client, "GET", archive, params={"deleted": True})
    await send(client, "DELETE", f"{archive}/{choice_id}", status=409)
    await send(client, "POST", f"{url}/restore", json={"revision": 3})
    assert (await send(client, "GET", f"{outline}/{node_id}"))["scene_ids"] == [
        scene_id
    ]
    await send(
        client, "PUT", draft, json={"revision": 5, "text": "Prose after restore"}
    )
    await send(client, "DELETE", url, params={"revision": 4})
    await send(client, "POST", f"{url}/erase", status=409, json={"revision": 3})
    await send(client, "DELETE", f"{url}/chosen", params={"deleted": True})
    await send(client, "DELETE", f"{archive}/{choice_id}", status=204)
    await send(
        client, "GET", f"{archive}/{choice_id}", status=404, params={"deleted": True}
    )
    await send(client, "POST", f"{url}/restore", json={"revision": 5})
    assert (await send(client, "GET", draft))["text"] == "Prose after restore"
    await send(client, "DELETE", url, params={"revision": 6})
    await send(client, "POST", f"{url}/erase", status=204, json={"revision": 7})
    assert not await send(client, "GET", archive, params={"deleted": True})
    await send(client, "POST", f"{url}/restore", json={"revision": 8})
    assert (await send(client, "GET", draft))["text"] == ""
    assert all(
        value not in caplog.text
        for value in (
            "Second window prose",
            "Polished draft prose",
            "Prose after restore",
        )
    )


async def test_assembly_report_and_markdown_include_all_four_cases(
    app, client, configured
):
    project = configured[1]
    unfinished = await make_scene(client, project, "Placed unfinished", placed=True)
    unchosen = await make_scene(client, project, "Placed without choice", placed=True)
    unplaced = await make_scene(client, project, "Unplaced with choice")
    extra = await make_scene(client, project, "Unplaced draft only")
    async with writer(app, configured) as (session, row):
        store = SceneStore(session, row)
        scene = await store.live.get(UUID(unfinished["id"]))
        version, _, _ = await generated(
            session, row, scene, text="Unfinished book text", stop="max_tokens"
        )
        await SceneVersions(store).choose(scene.id, version.id)

    for item, text, choose in (
        (unfinished, "Private polish", False),
        (unplaced, "Unplaced book text", True),
        (extra, "Unplaced private draft", False),
    ):
        endpoint = f"{path(project)}/{item['id']}"
        await send(
            client, "PUT", f"{endpoint}/draft", json={"revision": 0, "text": text}
        )
        if choose:
            await send(client, "PUT", f"{endpoint}/chosen", json={"draft_revision": 1})
    report = await send(client, "GET", f"{path(project)}/assembly")
    assert set(report["not_chosen"]) == {unchosen["id"], extra["id"]}
    assert report["draft_differs"] == report["unfinished"] == [unfinished["id"]]
    assert report["unplaced"] == [unplaced["id"]]
    export = f"/api/projects/{project}/export"
    response = await download(client, export, {"format": "markdown"})
    assert response.status_code == 200, response.text
    assert response.text.index("Unfinished book text") < response.text.index(
        "Placed without choice"
    )
    assert response.text.index("Placed without choice") < response.text.index(
        "Unplaced book text"
    )
    assert (
        "Private polish" not in response.text
        and "Unplaced private draft" not in response.text
    )
    assert "Not chosen yet" in response.text
    assert "Unplaced" in response.text
    assert "Not finished" in response.text
    assert "The export uses the chosen text." in response.text
    assert "Unplaced draft only" in response.text
    subset = await download(
        client,
        export,
        {
            "format": "markdown",
            "scope": "scenes",
            "scene_id": [unplaced["id"]],
        },
    )
    assert subset.status_code == 200
    assert "Unplaced book text" in subset.text
    assert "Unfinished book text" not in subset.text

    await send(
        client,
        "PUT",
        "/api/local/settings/locale",
        status=204,
        json={"locale": "zh-CN"},
    )
    chinese = await download(client, export, {"format": "markdown"})
    assert chinese.status_code == 200
    assert "还没选定" in chinese.text
    assert "未安放" in chinese.text
    assert "没写完" in chinese.text
    assert "工作稿与选定正文不同。导出用选定正文。" in chinese.text


async def test_version_numbers_keep_erased_gaps_per_scene_and_format(
    client, configured
):
    project = configured[1]
    scene = await make_scene(client, project, "Bell tower")
    url = f"{path(project)}/{scene['id']}"

    async def save(text, revision, scene_url=url, format="prose"):
        params = {"format": format}
        await send(
            client,
            "PUT",
            f"{scene_url}/draft",
            params=params,
            json={"text": text, "revision": revision},
        )
        return await send(
            client,
            "POST",
            f"{scene_url}/versions",
            status=201,
            params=params,
            json={"draft_revision": revision + 1},
        )

    first = await save("The bell rang.", 0)
    second = await save("The bell rang twice.", 1)
    assert [first["version_number"], second["version_number"]] == [1, 2]
    await send(client, "DELETE", f"{url}/versions/{first['id']}", status=204)
    third = await save("Someone answered.", 2)
    history = await send(client, "GET", f"{url}/versions")
    assert [(row["id"], row["version_number"]) for row in history] == [
        (third["id"], 3),
        (second["id"], 2),
    ]
    other = await make_scene(client, project, "The gate")
    other_version = await save("The gate opened.", 0, f"{path(project)}/{other['id']}")
    script = await save("The bell rings.", 0, format="screenplay")
    assert other_version["version_number"] == script["version_number"] == 1


async def test_scene_routes_are_all_isolated(client, configured, account_factory):
    project = configured[1]
    missing_parent = await make_node(client, project, "Private outline")
    scene = await make_scene(client, project)
    url = f"{path(project)}/{scene['id']}"
    await send(client, "PUT", f"{url}/draft", json={"revision": 0, "text": "Private"})
    version = await send(
        client, "POST", f"{url}/versions", status=201, json={"draft_revision": 1}
    )
    other_project = await create_project(client)

    def options(method, template):
        if (method, template) == ("GET", f"{SCENES_PATH}/assembly"):
            return {"params": {"scene_id": scene["id"]}}
        if method == "GET":
            return {}
        if method == "DELETE" and template.endswith("/{scene_id}"):
            return {"params": {"revision": 1}}
        if method == "DELETE":
            return {}
        if template == SCENES_PATH:
            return {"json": {"node_id": missing_parent}}
        if template.endswith("/context-preview"):
            return {"json": {"tool": "scene_approaches"}}
        if template.endswith("/checked"):
            return {
                "json": {
                    "prose_version_id": version["id"],
                    "screenplay_version_id": version["id"],
                }
            }
        if template.endswith("/move"):
            return {"json": {"revision": 1, "placed": False}}
        if template.endswith("/draft"):
            return {"json": {"revision": 1, "text": "Denied"}}
        if template.endswith("/draft/replace") or template.endswith("/chosen"):
            return (
                {"json": {"revision": 1, "version_id": version["id"]}}
                if method == "POST"
                else {"json": {"version_id": version["id"]}}
            )
        if template.endswith("/versions"):
            return {"json": {"draft_revision": 1}}
        if template.endswith("/{version_id}"):
            return {"json": {"note": "Denied", "expected_note": None}}
        return {"json": {"revision": 1}}

    async def deny_in(target, same_owner):
        for method, template in sorted(SCENE_ROUTES):
            endpoint = template.format(
                project_id=target,
                scene_id=scene["id"],
                version_id=version["id"],
                form="screenplay",
            )
            if same_owner and (method, template) == ("GET", SCENES_PATH):
                assert await send(client, method, endpoint) == []
            else:
                await send(
                    client, method, endpoint, status=404, **options(method, template)
                )

    await deny_in(other_project, True)
    export = f"/api/projects/{other_project}/export"
    params = {"format": "markdown", "scope": "scenes", "scene_id": scene["id"]}
    assert (await download(client, export, params)).status_code == 404
    another = await account_factory()
    client.cookies.clear()
    await login(client, another.email)
    await deny_in(project, False)
    await send(
        client, "GET", f"/api/projects/{project}/export", status=404, params=params
    )


async def test_partial_brief_edit_preserves_other_fields_and_hidden_cards(
    client, configured
):
    project = configured[1]
    entities = f"/api/projects/{project}/entities"
    place = await send(
        client,
        "POST",
        entities,
        status=201,
        json={"kind": "place", "name": "Test place"},
    )
    character = await send(
        client,
        "POST",
        entities,
        status=201,
        json={"kind": "character", "name": "Test actor"},
    )
    scene = await send(
        client,
        "POST",
        path(project),
        status=201,
        json={
            "title": "Example",
            "place_id": place["id"],
            "cast": [{"character_id": character["id"], "note": "Keep the cast note"}],
            "brief": {
                "notes": "Keep this note",
                "pov_id": character["id"],
                "reveals": "A sample line",
                "extra_card_ids": [character["id"]],
            },
        },
    )
    address = f"{path(project)}/{scene['id']}"
    for card in (place, character):
        await send(client, "DELETE", f"{entities}/{card['id']}", status=204)
    edited = await send(
        client,
        "PATCH",
        address,
        json={
            "revision": 1,
            "brief": {"target_length": 1800},
        },
    )
    assert edited["place_id"] is edited["brief"]["pov_id"] is None
    assert edited["missing_cards"] == {
        "place_id": place["id"],
        "pov_id": character["id"],
        "cast": [character["id"]],
        "extra_card_ids": [character["id"]],
    }
    assert edited["brief"]["notes"] == "Keep this note"
    assert edited["brief"]["reveals"] == "A sample line"
    for card in (place, character):
        await send(client, "POST", f"{entities}/{card['id']}/restore")
    restored = await send(client, "GET", address)
    assert restored["place_id"] == place["id"]
    assert restored["brief"]["pov_id"] == character["id"]
    assert restored["brief"]["target_length"] == 1800
    assert restored["cast"] == [
        {"character_id": character["id"], "note": "Keep the cast note"}
    ]
    assert restored["missing_cards"] == {
        "place_id": None,
        "pov_id": None,
        "cast": [],
        "extra_card_ids": [],
    }


async def test_conflict_retries_empty_draft_deleted_preview_and_note_guard(
    client, configured
):
    project = configured[1]
    scene = await make_scene(client, project)
    url = f"{path(project)}/{scene['id']}"
    data = {"revision": 0, "text": "Text from the other window"}
    saved = await send(client, "PUT", f"{url}/draft", json=data)
    assert await send(client, "PUT", f"{url}/draft", json=data) == saved
    assert await send(
        client, "POST", f"{url}/versions", json={"draft_revision": 1, "text": ""}
    ) == {"archived_version_id": None}
    assert await send(client, "GET", f"{url}/versions") == []
    chosen = await send(client, "PUT", f"{url}/chosen", json={"draft_revision": 1})
    version_url = f"{url}/versions/{chosen['chosen_version_id']}"
    patch = {"note": "Note from the first window", "expected_note": None}
    noted = await send(client, "PATCH", version_url, json=patch)
    assert await send(client, "PATCH", version_url, json=patch) == noted
    error = await send(
        client,
        "PATCH",
        version_url,
        status=409,
        json={"note": "Note from the second window", "expected_note": None},
    )
    assert error["error"]["code"] == "scenes.note_conflict"
    assert patch["note"] not in str(error)
    assert (await send(client, "GET", version_url))["note"] == patch["note"]
    await send(client, "PUT", f"{url}/draft", json={"revision": 1, "text": ""})
    assert (await send(client, "GET", url))["draft_differs"]
    save = await send(
        client, "PUT", f"{url}/draft", json={"revision": 2, "text": "More prose"}
    )
    await send(client, "DELETE", url, params={"revision": 1})
    await send(client, "GET", f"{url}/draft", status=404)
    assert await send(client, "GET", f"{url}/draft", params={"deleted": True}) == save


async def test_legacy_control_characters_in_versions_and_drafts_stay_readable(
    app, client, configured
):
    text = "Over the hill\facross the bridge"
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        scene = await store.create(ScenePlan(title="Crossing"))
        run, manifest = await start_run(session, project, scene)
        version = await SceneVersions(store).add_generated(
            scene.id,
            run.id,
            VersionText.model_validate({"text": text}, context=STORED_TEXT),
            manifest,
            parent_ids=[],
        )
    url = f"{path(configured[1])}/{scene.id}"
    assert (await send(client, "GET", f"{url}/versions/{version.id}"))["content"][
        "text"
    ] == text
    assert (
        await send(
            client,
            "POST",
            f"{url}/draft/replace",
            json={"revision": 0, "version_id": str(version.id)},
        )
    )["text"] == text
    assert (await send(client, "GET", f"{url}/draft"))["text"] == text


async def test_scene_and_cast_notes_accept_text_within_storage_limits(
    client, configured
):
    project = configured[1]
    character = await send(
        client,
        "POST",
        f"/api/projects/{project}/entities",
        status=201,
        json={"kind": "character", "name": "Sample"},
    )
    scene = await make_scene(client, project)
    url = f"{path(project)}/{scene['id']}"
    await send(
        client,
        "PATCH",
        url,
        status=422,
        json={"revision": 1, "brief": {"notes": "a" * 30_001}},
    )
    await send(
        client,
        "PATCH",
        url,
        status=422,
        json={
            "revision": 1,
            "cast": [{"character_id": character["id"], "note": "a" * 2_001}],
        },
    )
    saved = await send(
        client,
        "PATCH",
        url,
        json={
            "revision": 1,
            "brief": {"notes": "a" * 4_001},
            "cast": [{"character_id": character["id"], "note": "b" * 2_000}],
        },
    )
    assert len(saved["brief"]["notes"]) == 4_001
    assert len(saved["cast"][0]["note"]) == 2_000
