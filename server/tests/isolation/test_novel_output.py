import asyncio
import json
from io import BytesIO
from threading import Event, get_ident
from uuid import uuid4
from zipfile import ZipFile

from app.outputs import registry
from app.outputs.contracts import (
    DOCX_MEDIA_TYPE,
    EPUB_MEDIA_TYPE,
    OutputInfo,
    OutputReport,
)
from app.services.scene_data import ScenePlan, VersionText
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from tests.accounts.test_auth import login
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_isolation import OUTPUT_ROUTES, OUTPUTS_PATH, create_project
from tests.isolation.test_scene_api import make_scene, path, send
from tests.isolation.test_scenes import writer


def novel_path(project):
    return OUTPUTS_PATH.format(project_id=project, form="novel")


async def choose(client, project, scene, text):
    endpoint = f"{path(project)}/{scene['id']}"
    await send(client, "PUT", f"{endpoint}/draft", json={"revision": 0, "text": text})
    version = await send(
        client, "POST", f"{endpoint}/versions", status=201, json={"draft_revision": 1}
    )
    await send(client, "PUT", f"{endpoint}/chosen", json={"version_id": version["id"]})


async def test_ranged_report_matches_the_export(client, configured):
    project = configured[1]
    endpoint = novel_path(project)
    outside = await make_scene(client, project, "Outside gap", placed=True)
    written = await make_scene(client, project, "Inside chapter", placed=True)
    gap = await make_scene(client, project, "Inside gap", placed=True)
    excluded = await make_scene(client, project, "Inside omission", placed=True)
    unplaced = await make_scene(client, project, "Unplaced omission")
    await choose(client, project, written, "Tide turns.")
    layout = await send(client, "GET", f"{endpoint}/layout")
    await send(
        client,
        "PUT",
        f"{endpoint}/layout",
        json={
            "revision": layout["revision"],
            "settings": {**layout["settings"], "missing_text": "omit"},
            "marks": [
                {"scene_id": gap["id"], "start": "join"},
                {"scene_id": excluded["id"], "left_out": True},
                {"scene_id": unplaced["id"], "left_out": True},
            ],
        },
    )
    range_query = {"from": 2, "to": 2, "format": "markdown"}
    report = await send(
        client,
        "GET",
        f"{endpoint}/report",
        params={**range_query, "include_contents": True},
    )
    assert report["not_chosen"] == [gap["id"]]
    assert outside["id"] not in json.dumps(report)
    assert report["left_out"] == [excluded["id"]]
    assert report["unplaced"] == []
    assert report["contents"][0]["scenes"] == [written["id"], gap["id"]]
    assert report["missing_text"] == "omit"
    assert report["characters"] == len("Tide turns.")
    download = await client.get(f"{endpoint}/export", params=range_query)
    assert download.status_code == 200
    assert "Tide turns." in download.text and "Inside gap" not in download.text
    assert json.loads(download.headers["Inkstage-Output-Report"])["not_chosen"] == 1
    await send(client, "GET", f"{endpoint}/report", status=422, params={"from": 3})


async def test_export_keeps_chapter_start_ids_when_earlier_chapters_change(
    client, configured
):
    project = configured[1]
    endpoint = novel_path(project)
    before, first, last, after = [
        await make_scene(client, project, title, placed=True)
        for title in ("Before", "First", "Last", "After")
    ]
    query = {
        "format": "txt",
        "first_scene": first["id"],
        "last_scene": last["id"],
    }
    layout = await send(client, "GET", f"{endpoint}/layout")
    for before_is_out in (False, True):
        if before_is_out:
            layout = await send(
                client,
                "PUT",
                f"{endpoint}/layout",
                json={
                    "settings": layout["settings"],
                    "revision": layout["revision"],
                    "marks": [{"scene_id": before["id"], "left_out": True}],
                },
            )
        report = await send(
            client,
            "GET",
            f"{endpoint}/report",
            params={**query, "include_contents": True},
        )
        assert [chapter["scene_id"] for chapter in report["contents"]] == [
            first["id"],
            last["id"],
        ]
        download = await client.get(f"{endpoint}/export", params=query)
        assert download.status_code == 200
        assert "First" in download.text and "Last" in download.text
        assert "Before" not in download.text and "After" not in download.text
    await send(
        client,
        "PUT",
        f"{endpoint}/layout",
        json={
            "settings": layout["settings"],
            "revision": layout["revision"],
            "marks": [*layout["marks"], {"scene_id": last["id"], "start": "join"}],
        },
    )
    for route in ("report", "export"):
        error = await send(
            client, "GET", f"{endpoint}/{route}", status=409, params=query
        )
        assert error["error"]["code"] == "export.range_changed"
        await send(
            client,
            "GET",
            f"{endpoint}/{route}",
            status=422,
            params={**query, "from": 1},
        )


async def test_registry_layout_export_and_isolation(
    client, configured, account_factory, caplog
):
    project = configured[1]
    registry = await send(client, "GET", "/api/outputs")
    assert [(item["id"], item["formats"]) for item in registry] == [
        ("novel", ["txt", "markdown", "docx", "epub"]),
        ("screenplay", ["txt", "docx"]),
    ]
    assert [item["text_format"] for item in registry] == ["prose", "screenplay"]
    assert [item["inputs"] for item in registry] == [
        ["scenes", "layout"],
        ["scenes", "layout", "speakers", "prose_choice"],
    ]
    assert all(item["capabilities"] == [] for item in registry)
    endpoint = novel_path(project)
    scene = await make_scene(client, project, "Example title", placed=True)
    await choose(client, project, scene, "Invented chosen text\n\n    deeper")
    await send(
        client,
        "PUT",
        f"{path(project)}/{scene['id']}/draft",
        json={"revision": 1, "text": "Invented unsaved draft"},
    )
    layout = await send(client, "GET", f"{endpoint}/layout")
    assert layout["revision"] == 0
    assert layout["marks"] == layout["layout_changes"] == []
    assert layout["settings"]["form"] == "novel"
    assert "act_records" not in layout and "act_records" not in layout["settings"]
    layout["settings"]["paragraph_indent"] = False
    layout["settings"]["word_chapter_page_break"] = False
    write = {
        "settings": layout["settings"],
        "revision": 0,
        "marks": [
            {"scene_id": scene["id"], "start": "chapter", "heading": "Exact heading"}
        ],
    }
    saved = await send(client, "PUT", f"{endpoint}/layout", json=write)
    assert saved["revision"] == 1
    assert await send(client, "GET", f"{endpoint}/layout") == saved
    await send(client, "PUT", f"{endpoint}/layout", status=409, json=write)
    await send(
        client,
        "PUT",
        f"{endpoint}/layout",
        status=422,
        json={**write, "revision": 1, "act_records": []},
    )

    other_project = await create_project(client)
    other_scene = await make_scene(client, other_project, placed=True)
    wrong_mark = {**write, "revision": 1, "marks": [{"scene_id": other_scene["id"]}]}
    await send(client, "PUT", f"{endpoint}/layout", status=422, json=wrong_mark)
    assert (await send(client, "GET", f"{endpoint}/layout"))["revision"] == 1

    report = await send(client, "GET", f"{endpoint}/report")
    assert report["draft_differs"] == [scene["id"]]
    assert report["chapters"] == [
        {
            "scene_id": scene["id"],
            "characters": len("Invented chosen text\n\n    deeper"),
        }
    ]
    assert "Invented" not in json.dumps(report)
    download = await client.get(f"{endpoint}/export", params={"format": "txt"})
    assert download.status_code == 200
    assert download.content.endswith(
        b"Exact heading\r\nInvented chosen text\r\n\r\n    deeper\r\n"
    )
    assert download.headers["cache-control"] == "private, no-store"
    assert json.loads(download.headers["Inkstage-Output-Report"]) == {
        key: len(value) if isinstance(value, list) else value
        for key, value in report.items()
        if key not in {"contents", "layout_revision", "missing_text"}
    }
    assert report["layout_revision"] == saved["revision"]
    assert report["contents"] == []
    with_contents = await send(
        client, "GET", f"{endpoint}/report", params={"include_contents": True}
    )
    assert with_contents["contents"][0]["heading"] == "Exact heading"
    assert "Invented unsaved draft" not in download.text
    assert "Invented chosen text" not in caplog.text
    assert "Exact heading" not in caplog.text
    for fmt, mime, member in (
        ("docx", DOCX_MEDIA_TYPE, "word/document.xml"),
        ("epub", EPUB_MEDIA_TYPE, "EPUB/chapter-0001.xhtml"),
    ):
        packaged = await client.get(f"{endpoint}/export", params={"format": fmt})
        assert packaged.status_code == 200 and packaged.headers["content-type"] == mime
        assert packaged.headers["content-disposition"].startswith(
            f"attachment; filename=\"novel.{fmt}\"; filename*=UTF-8''"
        )
        assert (
            packaged.headers["Inkstage-Output-Report"]
            == download.headers["Inkstage-Output-Report"]
        )
        with ZipFile(BytesIO(packaged.content)) as archive:
            contents = archive.read(member)
            assert b"Invented chosen text" in contents
            assert b"Invented unsaved draft" not in contents
    await send(
        client,
        "GET",
        f"{endpoint}/export",
        params={"format": "txt", "from": 2},
        status=422,
    )
    screenplay = OUTPUTS_PATH.format(project_id=project, form="screenplay")
    screenplay_layout = await send(client, "GET", f"{screenplay}/layout")
    assert screenplay_layout["revision"] == 0
    assert screenplay_layout["settings"]["form"] == "screenplay"
    assert screenplay_layout["settings"]["episode_word"] == "集"
    screenplay_write = {
        "settings": {**screenplay_layout["settings"], "scene_numbering": "per_episode"},
        "revision": 0,
        "marks": [],
    }
    saved_screenplay = await send(
        client, "PUT", f"{screenplay}/layout", json=screenplay_write
    )
    assert saved_screenplay["settings"] == screenplay_write["settings"]
    assert await send(client, "GET", f"{screenplay}/layout") == saved_screenplay
    await send(
        client,
        "PUT",
        f"{endpoint}/layout",
        status=422,
        json={**screenplay_write, "revision": 1},
    )
    await send(
        client, "GET", f"{screenplay}/export", params={"format": "epub"}, status=422
    )

    other = await account_factory()
    client.cookies.clear()
    await login(client, other.email)
    await send(client, "GET", f"{screenplay}/report", status=404)
    await send(
        client, "GET", f"{screenplay}/export", params={"format": "docx"}, status=404
    )
    for method, template in OUTPUT_ROUTES:
        options = {}
        if method == "PUT":
            options["json"] = write
        elif template.endswith("/export"):
            options["params"] = {"format": "txt"}
        await send(
            client,
            method,
            template.format(project_id=project, form="novel"),
            status=404,
            **options,
        )


async def test_export_runs_through_registry_without_blocking_health(
    app,
    client,
    configured,
    monkeypatch,
):
    project = configured[1]
    endpoint = novel_path(project)
    paragraph = "甲" + " " * 29_998 + "#"
    async with writer(app, configured) as (session, row):
        store = SceneStore(session, row)
        versions = SceneVersions(store)
        for index in range(25):
            scene = await store.import_scene(
                ScenePlan(title=f"Sample {index}"), index + 1, None, None
            )
            version = await versions.import_version(
                scene, uuid4(), VersionText(text=paragraph), "author", "chosen", []
            )
            await versions.choose(scene.id, version.id)
    actual = registry.file_output("novel")
    loop = asyncio.get_running_loop()
    request_thread = get_ident()
    started = asyncio.Event()
    release = Event()
    calls = []

    class RecordedOutput:
        info = actual.info

        def render(self, ctx, format, options):
            loop.call_soon_threadsafe(started.set)
            assert get_ident() != request_thread
            assert str(ctx.project_id) == str(project)
            assert not hasattr(ctx, "session")
            assert not hasattr(ctx, "user_id")
            assert ctx.writing_language == "zh-Hans"
            assert len(ctx.assembly.scenes) == 25
            assert all(scene.text == paragraph for scene in ctx.assembly.scenes)
            calls.append(ctx.form)
            assert release.wait(timeout=8)
            return actual.render(ctx, format, options)

    monkeypatch.setitem(registry._FILE_OUTPUTS, "novel", RecordedOutput())
    download = asyncio.create_task(
        client.get(f"{endpoint}/export", params={"format": "markdown"})
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=6)
        healthy = await asyncio.wait_for(client.get("/api/health"), timeout=3)
        assert healthy.status_code == 200
        assert not download.done()
        release.set()
        measured_from = loop.time()
        healthy = await asyncio.wait_for(client.get("/api/health"), timeout=6)
        assert healthy.status_code == 200
        assert loop.time() - measured_from < 6
    finally:
        release.set()
        response = await download
    assert response.status_code == 200
    assert (
        json.loads(response.headers["Inkstage-Output-Report"])["characters"] == 750_000
    )
    assert calls == ["novel"]


async def test_context_only_delivers_declared_inputs_and_omits_excluded_scenes(
    client, configured, monkeypatch
):
    project = configured[1]
    endpoint = novel_path(project)
    included = await make_scene(client, project, "Visible scene", placed=True)
    omitted = await make_scene(client, project, "Excluded scene", placed=True)
    await choose(client, project, included, "Visible text")
    await choose(client, project, omitted, "Excluded text")
    await send(
        client,
        "PUT",
        f"{path(project)}/{omitted['id']}/draft",
        json={"revision": 1, "text": "Excluded draft"},
    )
    layout = await send(client, "GET", f"{endpoint}/layout")
    layout.pop("layout_changes")
    layout["marks"] = [{"scene_id": omitted["id"], "left_out": True}]
    await send(client, "PUT", f"{endpoint}/layout", json=layout)
    report = await send(client, "GET", f"{endpoint}/report")
    assert report["left_out"] == [omitted["id"]]
    assert report["draft_differs"] == []

    class ScenesOnly:
        info = OutputInfo(
            id="novel", inputs=("scenes",), text_format="prose", capabilities=()
        )

        def report(self, ctx, options):
            assert ctx.settings is None and ctx.marks == () and ctx.project_name == ""
            assert [(s.title, s.text) for s in ctx.assembly.scenes] == [
                ("Visible scene", "Visible text")
            ]
            assert not hasattr(ctx.assembly, "titles")
            return OutputReport()

    class LayoutOnly:
        info = OutputInfo(
            id="novel", inputs=("layout",), text_format="prose", capabilities=()
        )

        def report(self, ctx, options):
            assert ctx.settings.form == "novel" and ctx.assembly is None
            assert [str(mark.scene_id) for mark in ctx.marks] == [omitted["id"]]
            return OutputReport()

    for module in (ScenesOnly(), LayoutOnly()):
        monkeypatch.setitem(registry._FILE_OUTPUTS, "novel", module)
        await send(client, "GET", f"{endpoint}/report")


async def test_save_layout_returns_the_grouping_notices_for_the_write(
    client, configured
):
    project = configured[1]
    endpoint = novel_path(project) + "/layout"
    first = await make_scene(client, project, "Opening", placed=True)
    second = await make_scene(client, project, "Following", placed=True)
    initial = await send(client, "GET", endpoint)
    marks = [
        {"scene_id": first["id"], "start": "chapter", "heading": "Own heading"},
        {"scene_id": second["id"], "start": "join"},
    ]
    data = {"settings": initial["settings"], "marks": marks, "revision": 0}
    first_save = await send(client, "PUT", endpoint, json=data)
    assert first_save["revision"] == 1
    marks[0]["left_out"] = True
    second_save = await send(client, "PUT", endpoint, json={**data, "revision": 1})
    assert second_save["revision"] == 2
    assert any(
        change["code"] == "chapter_transferred"
        and change["scene_id"] == first["id"]
        and change["other_scene_id"] == second["id"]
        for change in second_save["layout_changes"]
    )
    assert (await send(client, "GET", endpoint))["layout_changes"] == []


async def test_export_labels_follow_project_language(client, configured):
    project = configured[1]
    endpoint = novel_path(project)
    await make_scene(client, project, "Awaiting text", placed=True)
    unplaced = await make_scene(client, project, "A spare scene", placed=False)
    await choose(client, project, unplaced, "For later.")

    chinese = await client.get(f"{endpoint}/export", params={"format": "txt"})
    assert chinese.status_code == 200
    assert "【此处缺：Awaiting text】" in chinese.text
    assert "尚未排入阅读顺序" in chinese.text
    for fmt, member in (("docx", "word/document.xml"), ("epub", "EPUB/nav.xhtml")):
        response = await client.get(f"{endpoint}/export", params={"format": fmt})
        assert response.status_code == 200
        with ZipFile(BytesIO(response.content)) as archive:
            assert "目录".encode() in archive.read(member)

    await send(
        client, "PATCH", f"/api/projects/{project}", json={"writing_language": "en-GB"}
    )
    english = await client.get(f"{endpoint}/export", params={"format": "txt"})
    assert english.status_code == 200
    assert "[Missing text: Awaiting text]" in english.text
    assert "Not placed in the order yet" in english.text
