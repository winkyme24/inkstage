import asyncio
import hashlib
import json
import os
import sys
import tracemalloc
from io import BytesIO
from random import Random
from time import perf_counter
from uuid import UUID, uuid4
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import true
from sqlalchemy.exc import IntegrityError

from app.api import manuscript_import
from app.core.config import SERVER_DIR
from app.db.models import ManuscriptReceipt
from app.services.manuscript_import import prepare, reader, word_archive, worker
from app.services.manuscript_import.word_reader import MC
from app.services.output_layouts import OutputLayouts
from app.services.projects import ProjectChildRepository, project_writer
from app.services.scene_data import ScenePlan, VersionText
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from tests.async_wait import active_timeout, wait_with_active_timeout
from tests.isolation.test_isolation import create_project
from tests.isolation.test_manuscript_reader import document, paragraph
from tests.test_identities import download as ticketed_download
from tests.test_identities import login


@pytest.fixture
def inline_manuscript_reader(monkeypatch):
    async def read(
        word, data, content_type, key, owner, project, *, fallback_title, confirming
    ):
        upload = worker.parse_upload(data, content_type)
        plan = reader.read_plan(
            upload.file,
            upload.filename,
            upload.encoding,
            upload.choices,
            confirming=confirming,
        )
        prepared = prepare.prepare(
            upload,
            plan,
            key,
            owner,
            project,
            fallback_title=fallback_title,
            confirming=confirming,
        )
        worker.warn_difference(prepared)
        return prepared

    monkeypatch.setattr(manuscript_import, "run_reader", read)


@pytest.fixture
async def manuscript_project(client, account_factory):
    account = await account_factory()
    await login(client, account.id)
    project = await create_project(client)
    root = f"/api/projects/{project}"
    return account.id, project, root


def files(
    source,
    *,
    name="sample.txt",
    choices=None,
    encoding=None,
    token=None,
    accepted_difference=None,
):
    result = {"file": (name, source.encode() if isinstance(source, str) else source)}
    for field, value in {
        "choices": json.dumps(choices) if choices is not None else None,
        "encoding": encoding,
        "token": token,
        "accepted_difference": accepted_difference,
    }.items():
        if value is not None:
            result[field] = (None, str(value))
    return result


async def post_preview(client, path, source, **options):
    response = await client.post(f"{path}/preview", files=files(source, **options))
    assert response.status_code == 200, response.text
    return response.json()


async def scene_and_text(client, root, identifier):
    response = await client.get(f"{root}/scenes/{identifier}")
    assert response.status_code == 200, response.text
    scene = response.json()
    response = await client.get(
        f"{root}/scenes/{identifier}/versions/{scene['chosen_version_id']}"
    )
    assert response.status_code == 200, response.text
    version = response.json()
    assert version["origin"] == version["saved_as"] == "imported"
    assert version["manifest"] is None
    return scene, version["content"]["text"]


async def test_word_repeated_alternatives_are_read_and_reported(
    client, manuscript_project
):
    newer, older = "字" * 900, "字词" * 450
    markup = (
        f'<w:p><w:r><mc:AlternateContent xmlns:mc="{MC[1:-1]}">'
        f"<mc:Choice><w:t>{newer}</w:t></mc:Choice>"
        f"<mc:Fallback><w:t>{older}</w:t></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )
    path = f"{manuscript_project[2]}/manuscript-import"
    preview = await post_preview(
        client, path, document(markup * 20), name="sample.docx"
    )
    report = preview["report"]
    assert [
        finding["text"]
        for finding in report["findings"]
        if finding["kind"] == "alternate_content"
    ] == [older] * 20
    assert report["figures"]["kept"] == len(newer) * 20
    assert report["figures"]["difference"] == 0


@pytest.mark.parametrize("name", ["sample.txt", "sample.md", "sample.docx"])
async def test_reader_deadline_kills_process_before_the_refusal(
    app, client, manuscript_project, monkeypatch, name
):
    children = []
    create = asyncio.create_subprocess_exec

    async def observe(*args, **kwargs):
        child = await create(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", observe)
    monkeypatch.setattr(manuscript_import, "READER_TIMEOUT", 1)
    path = f"{manuscript_project[2]}/manuscript-import"
    with monkeypatch.context() as stalled:
        stalled.setattr(
            worker, "COMMAND", (sys.executable, "-c", "import time; time.sleep(30)")
        )
        response = await client.post(
            f"{path}/preview",
            files=files(
                document(paragraph("Sample")) if name.endswith(".docx") else "Sample",
                name=name,
            ),
        )
    assert response.status_code == 408, response.text
    assert response.json()["error"]["code"] == "import.reader_timeout"
    assert response.json()["error"]["params"] == {"seconds": 1}
    assert len(children) == 1 and children[0].returncode is not None
    assert (await client.get(f"{manuscript_project[2]}/scenes")).json() == []
    assert not app.state.manuscript_slots.locked()
    monkeypatch.setattr(manuscript_import, "READER_TIMEOUT", 60)
    await post_preview(client, path, "Sample")
    assert len(children) == 2


async def test_reader_process_is_reused_across_formats_then_reaped(
    app, client, manuscript_project, monkeypatch
):
    children = []
    create = asyncio.create_subprocess_exec

    async def observe(*args, **kwargs):
        child = await create(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", observe)
    path = f"{manuscript_project[2]}/manuscript-import"
    plain = await post_preview(client, path, "First sample")
    markdown = await post_preview(
        client, path, "# Sample\nSecond sample", name="sample.md"
    )
    assert plain["sample"][0] == "First sample"
    assert markdown["sample"][0] == "# Sample\nSecond sample"
    first = await post_preview(
        client, path, document(paragraph("First sample")), name="sample.docx"
    )
    monkeypatch.setattr(worker, "IDLE_SECONDS", 0)
    # The reader also isolates ZIP input when the filename has a text suffix.
    second = await post_preview(
        client, path, document(paragraph("Second sample")), name="sample.txt"
    )
    assert first["sample"][0] == "First sample"
    assert second["sample"][0] == "Second sample"
    assert first["scenes"][0]["characters"] == len("First sample")
    assert second["scenes"][0]["characters"] == len("Second sample")
    assert len(children) == 1
    await wait_with_active_timeout(children[0].wait(), 10)

    monkeypatch.setattr(worker, "IDLE_SECONDS", 60)
    await post_preview(
        client, path, document(paragraph("Fresh sample")), name="sample.docx"
    )
    assert len(children) == 2
    assert children[1].returncode is None
    await app.state.reader_processes.close()
    assert children[1].returncode is not None


async def test_disconnect_reaps_the_worker_and_releases_the_only_reader_slot(
    app, client, manuscript_project, monkeypatch
):
    children = []
    starting = asyncio.Event()
    gone = asyncio.Event()
    create = asyncio.create_subprocess_exec

    async def observe(*args, **kwargs):
        child = await create(*args, **kwargs)
        children.append(child)
        starting.set()
        return child

    async def disconnecting(scope, receive, send):
        uploaded = False

        async def receive_with_disconnect():
            nonlocal uploaded
            if uploaded:
                await gone.wait()
                return {"type": "http.disconnect"}
            message = await receive()
            uploaded = message["type"] == "http.request" and not message.get(
                "more_body"
            )
            return message

        await app(scope, receive_with_disconnect, send)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", observe)
    monkeypatch.setattr(app.state, "manuscript_slots", asyncio.Semaphore(1))
    monkeypatch.setattr(app.state, "manuscript_uploads", asyncio.Semaphore(1))
    path = f"{manuscript_project[2]}/manuscript-import"
    async with AsyncClient(
        transport=ASGITransport(app=disconnecting),
        base_url=client.base_url,
        cookies=client.cookies,
        headers=client.headers,
    ) as leaving:
        with monkeypatch.context() as stalled:
            stalled.setattr(
                worker, "COMMAND", (sys.executable, "-c", "import time; time.sleep(30)")
            )
            request = asyncio.create_task(
                leaving.post(f"{path}/preview", files=files("Sample"))
            )
            try:
                await wait_with_active_timeout(starting.wait(), 10)
                assert app.state.manuscript_slots.locked()
                assert (await client.get("/api/health")).status_code == 200
                gone.set()
                response = await wait_with_active_timeout(request, 5)
                assert response.status_code == 499, response.text
            finally:
                if not request.done():
                    request.cancel()
                    await asyncio.gather(request, return_exceptions=True)
    assert len(children) == 1 and children[0].returncode is not None
    assert not app.state.manuscript_slots.locked()
    assert not app.state.manuscript_uploads.locked()
    assert (await post_preview(client, path, "Fresh sample"))["sample"][
        0
    ] == "Fresh sample"


async def test_imported_version_is_first_in_numbered_history(
    client, manuscript_project
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"
    source = "Chapter 1\nOpening words."
    preview = await post_preview(client, path, source)
    imported = await client.post(path, files=files(source, token=preview["token"]))
    assert imported.status_code == 201, imported.text
    scene_id = imported.json()["scene_ids"][0]
    scene = f"{root}/scenes/{scene_id}"

    versions = await client.get(f"{scene}/versions")
    assert versions.status_code == 200, versions.text
    assert [
        (version["origin"], version["version_number"]) for version in versions.json()
    ] == [("imported", 1)]
    draft = await client.put(
        f"{scene}/draft", json={"revision": 0, "text": "Edited words."}
    )
    assert draft.status_code == 200, draft.text
    saved = await client.post(
        f"{scene}/versions", json={"draft_revision": draft.json()["revision"]}
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["version_number"] == 2
    history = await client.get(f"{scene}/versions")
    assert history.status_code == 200, history.text
    assert [version["version_number"] for version in history.json()] == [2, 1]


async def test_preview_confirm_binds_exact_file_choices_project_and_owner(
    app, client, account_factory, manuscript_project
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    source = "Preface\n第一卷\n第一章 云\n  Body\n\nNext\n第二章 风\n  Last"
    choices = {"entries": [{"id": 1, "placement": "front_matter"}]}
    decoded = await post_preview(client, path, source, choices=choices)
    assert decoded == await post_preview(client, path, source, choices=choices)
    assert decoded["file_hash"] == hashlib.sha256(source.encode()).hexdigest()
    assert decoded["sample"][0].startswith("Preface\n第一卷\n第一章 云")
    assert (
        decoded["report"]["figures"]["source"] == decoded["report"]["figures"]["kept"]
    )
    assert (await client.get(f"{root}/scenes")).json() == []
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        layout = await OutputLayouts(session, project).get("novel")
        assert layout.revision == 0
        assert not layout.marks and not layout.settings.imported_front_matter

    created = await client.post(
        f"{root}/scenes",
        json={"title": "Existing sample", "placement": {"placed": True}},
    )
    assert created.status_code == 201, created.text
    existing = created.json()["id"]
    following = await client.post(
        f"{root}/scenes",
        json={"title": "Following sample", "placement": {"placed": True}},
    )
    assert following.status_code == 201, following.text
    next_choices = choices | {"after_scene_id": existing}
    untrusted = [
        files(source + "!", choices=choices, token=decoded["token"]),
        files(source, choices=next_choices, token=decoded["token"]),
        files(source, choices=choices, encoding="utf-8", token=decoded["token"]),
    ]
    for form in untrusted:
        response = await client.post(path, files=form)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "import.preview_changed"

    other_project = await create_project(client)
    response = await client.post(
        f"/api/projects/{other_project}/manuscript-import",
        files=files(source, choices=choices, token=decoded["token"]),
    )
    assert response.status_code == 409

    preview = await post_preview(client, path, source, choices=next_choices)
    assert preview["front_matter"] == [{"entry_id": 1, "characters": len("Preface")}]
    first_plan, next_plan = preview["scenes"]
    assert first_plan["characters"] == len("  BodyNext")
    assert next_plan["characters"] == len("  Last")
    assert first_plan["book_volume"] == next_plan["book_volume"] == "第一卷"
    assert first_plan["book_heading"].startswith("第一章")
    assert next_plan["book_heading"].startswith("第二章")
    response = await client.post(
        path, files=files(source, choices=next_choices, token=preview["token"])
    )
    assert response.status_code == 201, response.text
    imported = response.json()
    assert imported["report"] == preview["report"]
    scenes = (await client.get(f"{root}/scenes")).json()
    assert [scene["id"] for scene in scenes] == [
        existing,
        *imported["scene_ids"],
        following.json()["id"],
    ]
    assert [scene["title"] for scene in scenes[1:-1]] == ["云", "风"]
    scene, text = await scene_and_text(client, root, imported["scene_ids"][0])
    assert text == "  Body\n\nNext"
    assert scene["outline_node_ids"] == []
    assert scene["cast"] == [] and scene["place_id"] is None
    assert (
        await client.get(f"/api/projects/{other_project}/manuscript-import")
    ).json() == []
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        layout = await OutputLayouts(session, project).get("novel")
        assert layout.settings.imported_front_matter == ["Preface"]
        assert [
            (mark.start, mark.heading, mark.volume_heading) for mark in layout.marks
        ] == [
            ("volume", "第一章 云", "第一卷"),
            ("chapter", "第二章 风", None),
        ]

    other = await account_factory()
    await login(client, other.id)
    other_project = await create_project(client)
    assert (
        await client.post(f"{path}/preview", files=files(source))
    ).status_code == 404
    assert (
        await client.post(path, files=files(source, token=preview["token"]))
    ).status_code == 404
    assert (await client.delete(f"{path}/{imported['import_id']}")).status_code == 404
    assert (await client.get(path)).status_code == 404
    other_path = f"/api/projects/{other_project}/manuscript-import"
    assert (await client.get(other_path)).json() == []
    assert (
        await client.delete(f"{other_path}/{imported['import_id']}")
    ).status_code == 404


async def test_preview_reports_exact_difference_and_confirm_requires_it(
    client, manuscript_project, monkeypatch, caplog, inline_manuscript_reader
):
    path = f"{manuscript_project[2]}/manuscript-import"
    source = "Chapter 1 Sample\nInvented removed words\nChapter 2 End\nBody"
    read = reader.read_manuscript

    def lose_words(*args):
        parsed = read(*args)
        parsed.blocks[1].text = parsed.blocks[1].text.removesuffix(" words")
        return parsed

    monkeypatch.setattr(reader, "read_manuscript", lose_words)
    preview = await post_preview(client, path, source)
    report = preview["report"]
    assert report["figures"]["difference"] == len(" words")
    assert report["entries_with_difference"] == [1]
    assert report["difference_outside_entries"] == 0
    assert report["entries"][0]["heading"] == "Chapter 1 Sample"
    first = report["entries"][0]["figures"]
    assert first["source"] - first["kept"] - first["reported"] == 6
    for difference in [None, 0, 7]:
        response = await client.post(
            path,
            files=files(source, token=preview["token"], accepted_difference=difference),
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "import.difference_unaccepted"
        assert response.json()["error"]["params"] == {"difference": 6}
    assert (await client.get(f"{manuscript_project[2]}/scenes")).json() == []
    response = await client.post(
        path, files=files(source, token=preview["token"], accepted_difference=6)
    )
    assert response.status_code == 201, response.text
    assert "kind=text difference=6 entries=1" in caplog.text
    assert "Invented removed" not in caplog.text


async def test_import_can_be_removed_but_changed_marks_drafts_and_titles_stay(
    app, client, manuscript_project
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    source = "\n".join(f"Chapter {i} Sample\nInvented text {i}" for i in range(1, 5))
    preview = await post_preview(client, path, source)
    result = await client.post(path, files=files(source, token=preview["token"]))
    assert result.status_code == 201, result.text
    removed, changed_title, changed_draft, changed_mark = result.json()["scene_ids"]
    response = await client.patch(
        f"{root}/scenes/{changed_title}", json={"revision": 1, "title": "Edited sample"}
    )
    assert response.status_code == 200, response.text
    response = await client.put(
        f"{root}/scenes/{changed_draft}/draft",
        json={"revision": 0, "text": "Edited prose"},
    )
    assert response.status_code == 200, response.text
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        layouts = OutputLayouts(session, project)
        current = await layouts.get("novel")
        marks = [
            mark.model_copy(update={"heading": "Edited mark"})
            if mark.scene_id == UUID(changed_mark)
            else mark
            for mark in current.marks
        ]
        await layouts.save("novel", current.settings, marks, current.revision)
    response = await client.delete(f"{path}/{result.json()['import_id']}")
    assert response.status_code == 200, response.text
    assert response.json()["removed_scene_ids"] == [removed]
    assert set(response.json()["kept_scene_ids"]) == {
        changed_title,
        changed_draft,
        changed_mark,
    }
    [history] = (await client.get(path)).json()
    assert history["removed"] is True
    assert history["remaining_scene_count"] == 3
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        current = await OutputLayouts(session, project).get("novel")
        assert {str(mark.scene_id) for mark in current.marks} == {
            changed_title,
            changed_draft,
            changed_mark,
        }
    [deleted] = (await client.get(f"{root}/scenes", params={"deleted": True})).json()
    assert deleted["id"] == removed
    response = await client.post(
        f"{root}/scenes/{removed}/restore", json={"revision": deleted["revision"]}
    )
    assert response.status_code == 200, response.text
    assert (await scene_and_text(client, root, removed))[1] == "Invented text 1"
    export = await client.get(
        f"{root}/outputs/novel/export", params={"format": "markdown"}
    )
    assert export.status_code == 200, export.text
    assert "## Chapter 1 Sample" in export.text
    assert "## Edited mark" in export.text
    assert (await client.delete(f"{path}/{uuid4()}")).status_code == 404


@pytest.mark.parametrize("seed", range(14))
async def test_restore_imported_chapters_in_a_different_order(
    client, manuscript_project, inline_manuscript_reader, seed
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"

    async def add_scene(title: str) -> str:
        scene = await client.post(
            f"{root}/scenes", json={"title": title, "placement": {"placed": True}}
        )
        assert scene.status_code == 201, scene.text
        return scene.json()["id"]

    for index in range(seed % 3):
        await add_scene(f"Earlier {index}")
    source = (
        "第一卷 Quiet water\nOpening epigraph.\nChapter 1 Crossing\n"
        + "F" * 29_999
        + "\n"
        + "A" * 120
        + "\nChapter 2 Shelter\nStory B\n第二卷 Lanterns\nChapter 3 Morning\nStory C"
    )
    preview = await post_preview(client, path, source)
    confirmed = await client.post(path, files=files(source, token=preview["token"]))
    assert confirmed.status_code == 201, confirmed.text
    import_id = confirmed.json()["import_id"]
    scene_ids = confirmed.json()["scene_ids"]
    output = f"{root}/outputs/novel"
    later = [await add_scene(f"Later {index}") for index in range(seed // 3 % 3)]
    if later and seed % 2:
        layout = (await client.get(f"{output}/layout")).json()
        layout["marks"].append({"scene_id": later[0], "start": "continue"})
        connected = await client.put(
            f"{output}/layout",
            json={key: layout[key] for key in ("settings", "marks", "revision")},
        )
        assert connected.status_code == 200, connected.text
    original = await client.get(f"{output}/export", params={"format": "markdown"})
    assert original.status_code == 200, original.text
    original_marks = (await client.get(f"{output}/layout")).json()["marks"]
    removal = await client.delete(f"{path}/{import_id}")
    assert removal.status_code == 200, removal.text
    assert removal.json()["removed_scene_ids"] == scene_ids

    if seed == 13:
        bundle = await ticketed_download(
            client, f"{root}/export", {"format": "bundle", "history": True}
        )
        assert bundle.status_code == 200, bundle.text
        copied = await client.post("/api/projects/import", json=bundle.json())
        assert copied.status_code == 201, copied.text
        root = f"/api/projects/{copied.json()['project_id']}"
        output = f"{root}/outputs/novel"
    trashed = (await client.get(f"{root}/scenes", params={"deleted": True})).json()
    assert len(trashed) == len(scene_ids)
    Random(seed).shuffle(trashed)
    for scene in trashed:
        restored = await client.post(
            f"{root}/scenes/{scene['id']}/restore", json={"revision": scene["revision"]}
        )
        assert restored.status_code == 200, restored.text

    exported = await client.get(f"{output}/export", params={"format": "markdown"})
    assert exported.status_code == 200, exported.text
    if seed == 13:
        assert exported.text.splitlines()[1:] == original.text.splitlines()[1:]
        return
    assert exported.content == original.content
    restored_marks = (await client.get(f"{output}/layout")).json()["marks"]
    assert sorted(original_marks, key=lambda mark: mark["scene_id"]) == sorted(
        restored_marks, key=lambda mark: mark["scene_id"]
    )


@pytest.mark.parametrize("cut", [False, True])
async def test_import_restore_uses_ordinary_grouping_until_the_original_place_is_intact(
    app, client, manuscript_project, inline_manuscript_reader, cut
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    output = f"{root}/outputs/novel"
    left, right = [
        await client.post(
            f"{root}/scenes", json={"title": title, "placement": {"placed": True}}
        )
        for title in ("Earlier", "Later")
    ]
    assert left.status_code == right.status_code == 201
    left_id, right_id = left.json()["id"], right.json()["id"]
    heading = "Chapter 2 Sample"
    prose = ("R" * 29_900 + "\n" + "S" * 600) if cut else "Invented prose."
    source = f"第一卷 Lanterns\n{heading}\n{prose}"
    choices = {"after_scene_id": left_id}
    preview = await post_preview(client, path, source, choices=choices)
    confirmed = await client.post(
        path, files=files(source, choices=choices, token=preview["token"])
    )
    assert confirmed.status_code == 201, confirmed.text
    scene_ids = confirmed.json()["scene_ids"]
    assert len(scene_ids) == (2 if cut else 1)
    before = await client.get(f"{output}/export", params={"format": "markdown"})
    assert before.status_code == 200, before.text
    removed = await client.delete(f"{path}/{confirmed.json()['import_id']}")
    assert removed.status_code == 200, removed.text
    if not cut:
        layout = (await client.get(f"{output}/layout")).json()
        edited = await client.put(
            f"{output}/layout",
            json={
                "settings": layout["settings"],
                "revision": layout["revision"],
                "marks": [{"scene_id": right_id, "start": "continue"}],
            },
        )
        assert edited.status_code == 200, edited.text

    restored = await client.post(
        f"{root}/scenes/{scene_ids[-1]}/restore", json={"revision": 2}
    )
    assert restored.status_code == 200, restored.text
    notices = restored.json()["layout_changes"]
    assert all(notice["code"] != "marks_restored" for notice in notices)
    assert any(notice["code"] == "break_added" for notice in notices)
    offered = next(
        notice for notice in notices if notice["code"] == "import_start_available"
    )
    if not cut:
        assert offered["chapter"] == heading
    report = await client.get(f"{output}/report", params={"include_contents": True})
    assert report.status_code == 200, report.text
    assert report.json()["contents"][0]["scenes"] == [
        left_id,
        scene_ids[-1],
        *([] if cut else [right_id]),
    ]
    piece = f"{root}/scenes/{scene_ids[-1]}"
    revision = restored.json()["revision"]
    deleted_again = await client.delete(piece, params={"revision": revision})
    assert deleted_again.status_code == 200, deleted_again.text
    restored_again = await client.post(
        f"{piece}/restore", json={"revision": revision + 1}
    )
    assert restored_again.status_code == 200, restored_again.text
    repeated = restored_again.json()["layout_changes"]
    assert any(notice["code"] == "import_start_available" for notice in repeated)
    if cut:
        assert any(notice["code"] == "break_added" for notice in repeated)
    layout = (await client.get(f"{output}/layout")).json()
    marks = {mark["scene_id"]: mark for mark in layout["marks"]}
    assert marks[scene_ids[-1]]["start"] == "join"
    [offer] = layout["layout_changes"]
    assert offer["code"] == "import_start_available"
    if cut:
        assert "original_mark" not in offer
        returned_start = await client.post(
            f"{root}/scenes/{scene_ids[0]}/restore", json={"revision": 2}
        )
        assert returned_start.status_code == 200, returned_start.text
        after = await client.get(f"{output}/export", params={"format": "markdown"})
        assert after.status_code == 200, after.text
        assert after.content == before.content
        assert not (await client.get(f"{output}/layout")).json()["layout_changes"]
    else:
        assert offer["original_mark"] == offered["original_mark"]
        assert offer["original_mark"]["heading"] == heading
        saved = await client.put(
            f"{output}/layout",
            json={
                "settings": layout["settings"],
                "revision": layout["revision"],
                "marks": [marks[right_id], offer["original_mark"]],
            },
        )
        assert saved.status_code == 200, saved.text
        assert not saved.json()["layout_changes"]
        exported = await client.get(f"{output}/export", params={"format": "markdown"})
        assert heading in exported.text

        stored = (await client.get(f"{output}/layout")).json()
        assert not stored["layout_changes"]
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        [row] = await OutputLayouts(session, project).rows.list()
        assert all(record["scene_id"] not in scene_ids for record in row.act_records)


async def test_ordinary_neighbour_restore_leaves_the_import_heading_on_offer(
    client, manuscript_project, inline_manuscript_reader
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"
    left = await client.post(
        f"{root}/scenes", json={"title": "Earlier", "placement": {"placed": True}}
    )
    assert left.status_code == 201, left.text
    neighbour = left.json()
    choices = {"after_scene_id": neighbour["id"]}
    source = "Chapter 1 Lanterns\nInvented prose."
    preview = await post_preview(client, path, source, choices=choices)
    confirmed = await client.post(
        path, files=files(source, choices=choices, token=preview["token"])
    )
    assert confirmed.status_code == 201, confirmed.text
    [scene_id] = confirmed.json()["scene_ids"]
    removed = await client.delete(f"{path}/{confirmed.json()['import_id']}")
    assert removed.status_code == 200, removed.text
    left_path = f"{root}/scenes/{neighbour['id']}"
    deleted = await client.delete(left_path, params={"revision": neighbour["revision"]})
    assert deleted.status_code == 200, deleted.text
    restored = await client.post(
        f"{root}/scenes/{scene_id}/restore", json={"revision": 2}
    )
    assert restored.status_code == 200, restored.text
    returned_neighbour = await client.post(
        f"{left_path}/restore", json={"revision": neighbour["revision"] + 1}
    )
    assert returned_neighbour.status_code == 200, returned_neighbour.text
    layout = (await client.get(f"{root}/outputs/novel/layout")).json()
    [offer] = layout["layout_changes"]
    assert offer["original_mark"]["heading"] == "Chapter 1 Lanterns"
    assert offer["original_mark"] not in layout["marks"]


@pytest.mark.usefixtures("core_migration_db")
async def test_manuscript_receipts_migrate_with_history_and_stay_out_of_bundles(
    app, client, manuscript_project, settings, monkeypatch, inline_manuscript_reader
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    source = "Opening note\nChapter 1 Sample\nStory."
    choices = {"entries": [{"id": 1, "placement": "front_matter"}]}
    preview = await post_preview(client, path, source, choices=choices)
    form = files(source, choices=choices, token=preview["token"])
    first = await client.post(path, files=form)
    assert first.status_code == 201, first.text
    first_id = first.json()["import_id"]
    removal = await client.delete(f"{path}/{first_id}")
    assert removal.status_code == 200, removal.text
    second = await client.post(path, files=form)
    assert second.status_code == 201, second.text
    active_id = second.json()["import_id"]
    assert active_id != first_id
    history = (await client.get(path)).json()
    assert {row["import_id"]: row["removed"] for row in history} == {
        first_id: True,
        active_id: False,
    }
    [active_scene] = second.json()["scene_ids"]
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        scenes = SceneStore(session, project)
        scene = await scenes.live.get(UUID(active_scene))
        assert scene.chosen_version_id is not None
        prose_id = scene.chosen_version_id
        screenplay = SceneVersions(scenes, "screenplay")
        adapted = await screenplay.import_version(
            scene,
            uuid4(),
            VersionText(text="Invented adaptation."),
            "author",
            "kept",
            [],
            source_version_id=prose_id,
        )
        adapted_id = adapted.id
        await screenplay.choose(scene.id, adapted_id)
        orphan_scene_id = (await scenes.create(ScenePlan(title="Legacy sample"))).id
    await app.state.session_factory.kw["bind"].dispose()
    config = Config(str(SERVER_DIR / "alembic.ini"))
    monkeypatch.setenv("INKSTAGE_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
    await asyncio.to_thread(command.downgrade, config, "0019")
    try:
        async with project_writer(
            app.state.write_session_factory, owner, project_id
        ) as (
            session,
            project,
        ):
            [row] = await OutputLayouts(session, project).rows.list()
            legacy = row.settings["_manuscript_receipts"]
            assert set(legacy) == {first_id, active_id}
            assert legacy[first_id]["removed"] is True
            assert legacy[active_id]["front_count"] == 1
            assert legacy[active_id]["claims_hash"]
            assert not legacy[first_id]["front_hash"]
            scenes = SceneStore(session, project)
            scene = await scenes.live.get(orphan_scene_id)
            orphan = await SceneVersions(scenes)._insert_version(
                scene,
                VersionText(text="Invented legacy prose."),
                "imported",
                "imported",
                [],
                import_id=uuid4(),
            )
            orphan_id = orphan.id
    finally:
        await app.state.session_factory.kw["bind"].dispose()
        await asyncio.to_thread(command.upgrade, config, "head")
    await asyncio.to_thread(command.check, config)

    await login(client, owner)
    assert (await client.get(path)).json() == history
    replay = await client.post(path, files=form)
    assert replay.status_code == 201, replay.text
    assert replay.json() == second.json()
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        [row] = await OutputLayouts(session, project).rows.list()
        assert "_manuscript_receipts" not in row.settings
        scenes = SceneStore(session, project)
        scene = await scenes.live.get(UUID(active_scene))
        assert scene.chosen_version_id == prose_id
        prose = SceneVersions(scenes)
        assert (await prose.get_version(scene.id, prose_id)).import_id == UUID(
            active_id
        )
        orphan = await prose.get_version(orphan_scene_id, orphan_id)
        assert (
            orphan.import_id is None
            and orphan.content["text"] == "Invented legacy prose."
        )
        adapted = await SceneVersions(scenes, "screenplay").get_version(
            scene.id, adapted_id
        )
        assert adapted.source_version_id == prose_id
    bundle = await ticketed_download(
        client, f"{root}/export", {"format": "bundle", "history": True}
    )
    assert bundle.status_code == 200, bundle.text
    assert all(
        value not in bundle.text
        for value in (first_id, active_id, "_manuscript_receipts", "claims_hash")
    )
    uploaded = await client.post("/api/projects/import", json=bundle.json())
    assert uploaded.status_code == 201, uploaded.text
    copy_id = uploaded.json()["project_id"]
    assert (await client.get(f"/api/projects/{copy_id}/manuscript-import")).json() == []


async def test_version_import_receipt_must_match_the_owner_and_project(
    app, client, manuscript_project, account_factory
):
    owner, project_id, _ = manuscript_project
    same_owner_project = await create_project(client)
    stranger = await account_factory()
    await login(client, stranger.id)
    stranger_project = await create_project(client)
    writer = app.state.write_session_factory
    for receipt_owner, receipt_project in (
        (owner, same_owner_project),
        (stranger.id, stranger_project),
    ):
        async with project_writer(writer, receipt_owner, receipt_project) as (
            session,
            project,
        ):
            receipt = await ProjectChildRepository(
                session, ManuscriptReceipt, project, true()
            ).create(data={})
            receipt_id = receipt.id
        with pytest.raises(IntegrityError, match="(?i)foreign key"):
            async with project_writer(writer, owner, project_id) as (session, project):
                scenes = SceneStore(session, project)
                scene = await scenes.create(ScenePlan(title="Sample scene"))
                await SceneVersions(scenes)._insert_version(
                    scene,
                    VersionText(text="Invented prose."),
                    "imported",
                    "imported",
                    [],
                    import_id=receipt_id,
                )


async def test_changed_encoding_changes_sample_and_keeps_project_empty(
    client, manuscript_project
):
    source = "楔子\n窗邊".encode("big5")
    path = f"{manuscript_project[2]}/manuscript-import"
    default = await post_preview(client, path, source)
    chosen = await post_preview(client, path, source, encoding="big5")
    assert default["encoding"] == "gb18030"
    assert chosen["encoding"] == "big5"
    assert chosen["sample"][0] == "楔子\n窗邊"
    assert default["sample"] != chosen["sample"]
    assert default["token"] != chosen["token"]
    for payload, name, expected in [
        (
            document("", {"word/document.xml": b"<!DOCTYPE a><a/>"}),
            "a.docx",
            "import.word_invalid",
        ),
        (b"\xff", "a.txt", "import.encoding_invalid"),
        (b"", "a.txt", "import.empty_manuscript"),
        (b"\r\n \t\n", "a.txt", "import.empty_manuscript"),
        ("\n　\r\n".encode("utf-16"), "a.md", "import.empty_manuscript"),
        (document("<w:p/>"), "a.docx", "import.empty_manuscript"),
        (document(paragraph(" ") + paragraph("")), "a.docx", "import.empty_manuscript"),
    ]:
        response = await client.post(f"{path}/preview", files=files(payload, name=name))
        assert response.status_code == 422
        assert response.json()["error"]["code"] == expected
    assert (await client.get(f"{manuscript_project[2]}/scenes")).json() == []


async def test_reader_safety_refusal_translates_at_the_api(
    client, manuscript_project, monkeypatch, inline_manuscript_reader
):
    path = f"{manuscript_project[2]}/manuscript-import"
    monkeypatch.setattr(word_archive, "reader_safe", lambda: False)
    response = await client.post(
        f"{path}/preview",
        files=files(document(paragraph("Invented text")), name="sample.docx"),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "import.reader_unsafe"
    assert (await post_preview(client, path, "Invented text"))["kind"] == "text"
    assert (await client.get(f"{manuscript_project[2]}/scenes")).json() == []


@pytest.mark.parametrize("word", [False, True])
async def test_round_trip_preserves_headings_indents_empty_lines_and_continuations(
    app, client, manuscript_project, word
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    lines = [
        "第一卷",
        "第37章 风",
        "　　Sample",
        "",
        "X" * 18_000,
        "Y" * 18_000,
        "Chapter 38",
        "End",
    ]
    source = document("".join(map(paragraph, lines))) if word else "\n".join(lines)
    options = {"name": "sample.docx" if word else "sample.txt"}
    preview = await post_preview(client, path, source, **options)
    response = await client.post(
        path, files=files(source, token=preview["token"], **options)
    )
    assert response.status_code == 201, response.text
    identifiers = response.json()["scene_ids"]
    assert len(identifiers) == 3
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        layout = await OutputLayouts(session, project).get("novel")
        marks = {str(mark.scene_id): mark for mark in layout.marks}
    assert [marks[identifier].start for identifier in identifiers] == [
        "volume",
        "continue",
        "chapter",
    ]
    # Reconstruct the input format to compare the reader's two passes directly.
    exported = []
    for identifier in identifiers:
        mark = marks[identifier]
        exported.extend(
            heading for heading in (mark.volume_heading, mark.heading) if heading
        )
        _, text = await scene_and_text(client, root, identifier)
        exported.extend(text.split("\n"))
    assert exported == lines
    rendered = (
        document("".join(map(paragraph, exported))) if word else "\n".join(exported)
    )
    read_back = await post_preview(client, path, rendered, **options)
    assert read_back["entries"] == preview["entries"]
    assert read_back["report"]["figures"] == preview["report"]["figures"]

    output = f"{root}/outputs/novel"
    layout = (await client.get(f"{output}/layout")).json()
    layout["settings"]["paragraph_indent"] = False
    saved = await client.put(
        f"{output}/layout",
        json={key: layout[key] for key in ("settings", "revision", "marks")},
    )
    assert saved.status_code == 200, saved.text
    download = await client.get(f"{output}/export", params={"format": "txt"})
    assert download.status_code == 200, download.text
    # The exporter adds the book title and a blank line before each heading.
    exported_book = download.text.split("第一卷", 1)[1]
    assert exported_book.split("\r\n") == [
        "",
        "",
        *lines[1:6],
        "",
        *lines[6:],
        "",
    ]


async def test_export_preserves_unheaded_front_and_volume_prose(
    client, manuscript_project
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"
    opening, volume, epigraph, chapter, body = (
        "Lights on the river.",
        "第一卷 Lanterns",
        "Every lamp needs a keeper.",
        "第一章 Crossing",
        "The ferry set out.",
    )
    lines = [opening, volume, epigraph, chapter, body]
    source = "\n".join(lines)
    preview = await post_preview(client, path, source)
    assert preview["scenes"][0]["title"] == opening
    confirmed = await client.post(path, files=files(source, token=preview["token"]))
    assert confirmed.status_code == 201, confirmed.text

    report = await client.get(
        f"{root}/outputs/novel/report", params={"include_contents": True}
    )
    assert report.status_code == 200, report.text
    assert [item["heading"] for item in report.json()["contents"]] == [
        "",
        "",
        chapter,
    ]

    output = f"{root}/outputs/novel/export"
    plain = await client.get(output, params={"format": "txt"})
    assert plain.status_code == 200, plain.text
    assert [line.strip() for line in plain.text.splitlines() if line.strip()][
        1:
    ] == lines
    markdown = await client.get(output, params={"format": "markdown"})
    assert markdown.status_code == 200, markdown.text
    assert [line for line in markdown.text.splitlines() if line.startswith("#")][
        1:
    ] == [
        f"## {volume}",
        f"### {chapter}",
    ]
    assert all(markdown.text.count(text) == 1 for text in (opening, epigraph, body))

    word = await client.get(output, params={"format": "docx"})
    assert word.status_code == 200, word.text
    with ZipFile(BytesIO(word.content)) as archive:
        document = fromstring(archive.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    headings = []
    for element in document.findall(".//w:body/w:p", ns):
        style = element.find("w:pPr/w:pStyle", ns)
        if style is not None and style.get(f"{{{ns['w']}}}val", "").startswith(
            "Heading"
        ):
            headings.append(
                "".join(node.text or "" for node in element.findall(".//w:t", ns))
            )
    assert headings == [volume, chapter]
    assert len(document.findall(".//w:hyperlink", ns)) == 2
    word_text = "".join(document.itertext())
    assert all(word_text.count(text) == 1 for text in (opening, epigraph, body))

    epub = await client.get(output, params={"format": "epub"})
    assert epub.status_code == 200, epub.text
    with ZipFile(BytesIO(epub.content)) as archive:
        pages = [
            fromstring(archive.read(name))
            for name in archive.namelist()
            if name.endswith(".xhtml") and name != "EPUB/nav.xhtml"
        ]
        contents = archive.read("EPUB/nav.xhtml").decode()
    xhtml = "{http://www.w3.org/1999/xhtml}"
    assert [
        item.text
        for page in pages[1:]
        for item in page.iter()
        if item.tag in {xhtml + "h1", xhtml + "h2"}
    ] == [volume, chapter]
    epub_text = "".join("".join(page.itertext()) for page in pages)
    assert all(
        epub_text.count(text) == 1 and text not in contents
        for text in (opening, epigraph, body)
    )


async def test_manifest_lists_imports_and_concurrent_confirm_replays_receipt(
    app,
    client,
    manuscript_project,
):
    owner, project_id, root = manuscript_project
    path = f"{root}/manuscript-import"
    source = (
        "Preface\nChapter 1 Rain\n"
        + "A" * 29_900
        + "\n"
        + "B" * 500
        + "\nChapter 2 Wind\nBody"
    )
    choices = {"entries": [{"id": 1, "placement": "front_matter"}]}
    preview = await post_preview(client, path, source, choices=choices)
    assert (await client.get(path)).json() == []
    assert [
        (row["entry_id"], row["title"], row["part"], row["parts"], row["position"])
        for row in preview["scenes"]
    ] == [(2, "Rain", 1, 2, 1), (2, "Rain", 2, 2, 2), (3, "Wind", 1, 1, 3)]
    assert [row["place"]["line"] for row in preview["scenes"]] == [2, 4, 5]
    assert preview["scenes"][1]["place"]["column"] == 1

    async def confirm():
        result = await client.post(
            path, files=files(source, choices=choices, token=preview["token"])
        )
        assert result.status_code == 201, result.text
        return result.json()

    first, second = await asyncio.gather(confirm(), confirm())
    assert first == second == await confirm()
    assert first["import_id"] == preview["import_id"]
    assert first["report"] == preview["report"]
    app.state.manuscript_key = bytes(32)
    assert await confirm() == first
    wrong = await client.post(
        path, files=files(source + "!", choices=choices, token=preview["token"])
    )
    assert wrong.status_code == 409
    listed = await client.get(path)
    assert listed.status_code == 200
    [summary] = listed.json()
    assert summary == {
        "import_id": first["import_id"],
        "removed": False,
        "created_at": summary["created_at"],
        "chapter_count": 2,
        "remaining_chapter_count": 2,
        "scene_count": 3,
        "remaining_scene_count": 3,
    }
    assert (await client.delete(f"{path}/{first['import_id']}")).status_code == 200
    [summary] = (await client.get(path)).json()
    assert summary["removed"] is True
    assert summary["remaining_scene_count"] == 0
    assert summary["remaining_chapter_count"] == 0
    assert (await client.get(f"{root}/scenes")).json() == []
    reopened, concurrent = await asyncio.gather(confirm(), confirm())
    assert reopened == concurrent == await confirm()
    assert reopened["import_id"] != first["import_id"]
    assert set(reopened["scene_ids"]).isdisjoint(first["scene_ids"])
    assert reopened["remaining_scene_ids"] == reopened["scene_ids"]
    assert len((await client.get(f"{root}/scenes")).json()) == 3
    assert (await client.delete(f"{path}/{reopened['import_id']}")).status_code == 200
    async with project_writer(app.state.write_session_factory, owner, project_id) as (
        session,
        project,
    ):
        settings = (await OutputLayouts(session, project).get("novel")).settings
        assert not settings.imported_front_matter


async def test_front_matter_only_import_is_replayable_and_removable(
    client, manuscript_project
):
    path = f"{manuscript_project[2]}/manuscript-import"
    source = "Preface\nChapter 1 Rain\nBody"
    choices = {
        "entries": [
            {"id": 1, "placement": "front_matter"},
            {"id": 2, "placement": "omit"},
        ]
    }
    preview = await post_preview(client, path, source, choices=choices)
    form = files(source, choices=choices, token=preview["token"])
    first = await client.post(path, files=form)
    assert first.status_code == 201, first.text
    assert first.json()["scene_ids"] == []
    assert (await client.post(path, files=form)).json() == first.json()
    [summary] = (await client.get(path)).json()
    assert summary["removed"] is False
    assert summary["scene_count"] == summary["chapter_count"] == 0
    assert (await client.delete(f"{path}/{preview['import_id']}")).status_code == 200
    [summary] = (await client.get(path)).json()
    assert summary["removed"] is True
    preview_again = await post_preview(client, path, source, choices=choices)
    assert preview_again["token"] == preview["token"]
    assert preview_again["import_id"] != preview["import_id"]
    imported_again = await client.post(path, files=form)
    assert imported_again.status_code == 201
    assert imported_again.json()["import_id"] == preview_again["import_id"]


async def test_replayed_confirmation_reports_which_scenes_still_exist(
    client, manuscript_project
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"
    source = "Chapter 1\nOpening\nChapter 2\nEnd"
    preview = await post_preview(client, path, source)
    form = files(source, token=preview["token"])
    first = await client.post(path, files=form)
    assert first.status_code == 201
    first_id, second_id = first.json()["scene_ids"]
    assert first.json()["remaining_scene_ids"] == [first_id, second_id]
    deleted = await client.delete(f"{root}/scenes/{first_id}", params={"revision": 1})
    assert deleted.status_code == 200
    replay = await client.post(path, files=form)
    assert replay.status_code == 201
    assert replay.json()["import_id"] == first.json()["import_id"]
    assert replay.json()["scene_ids"] == [first_id, second_id]
    assert replay.json()["remaining_scene_ids"] == [second_id]


async def test_heading_choices_recompute_preview_and_bind_confirmation(
    client, manuscript_project
):
    path = f"{manuscript_project[2]}/manuscript-import"
    source = (
        "Chapter 1 Harbor\nOpen water\n第三回他记得清清楚楚，\n"
        "Rain\nChapter 2 Dusk\nWind"
    )
    before = await post_preview(client, path, source)
    assert [row["status"] for row in before["heading_candidates"]] == [
        "heading",
        "doubtful",
        "heading",
    ]
    choices = {
        "doubtful_headings": "heading",
        "headings": [{"part": "text", "line": 5, "heading": False}],
    }
    after = await post_preview(client, path, source, choices=choices)
    assert [item["heading"] for item in after["entries"]] == [
        "Chapter 1 Harbor",
        "第三回他记得清清楚楚，",
    ]
    assert (
        await client.post(
            path, files=files(source, token=before["token"], choices=choices)
        )
    ).status_code == 409
    result = await client.post(
        path, files=files(source, token=after["token"], choices=choices)
    )
    assert result.status_code == 201, result.text
    assert result.json()["report"]["figures"]["difference"] == 0
    rejected = await post_preview(
        client, path, source, choices={"doubtful_headings": "text"}
    )
    assert [item["status"] for item in rejected["heading_candidates"]] == [
        "heading",
        "text",
        "heading",
    ]
    invalid = {"headings": [{"part": "text", "line": 99, "heading": True}]}
    assert (
        await client.post(f"{path}/preview", files=files(source, choices=invalid))
    ).status_code == 422


async def test_removal_tracks_identical_front_matter_from_separate_imports(
    client, manuscript_project
):
    root = manuscript_project[2]
    path = f"{root}/manuscript-import"
    imports = []
    choices = {"entries": [{"id": 1, "placement": "front_matter"}]}
    for chapter in ("Dawn", "Dusk"):
        source = f"Sample preface\nChapter 1 {chapter}\nBody"
        preview = await post_preview(client, path, source, choices=choices)
        response = await client.post(
            path, files=files(source, choices=choices, token=preview["token"])
        )
        assert response.status_code == 201, response.text
        imports.append(response.json()["import_id"])

    for identifier, expected in zip(imports, (["Sample preface"], []), strict=True):
        assert (await client.delete(f"{path}/{identifier}")).status_code == 200
        layout = await client.get(f"{root}/outputs/novel/layout")
        assert layout.json()["settings"]["imported_front_matter"] == expected


async def test_stalled_uploads_leave_processing_slots_free(
    app, client, manuscript_project, inline_manuscript_reader
):
    path = f"{manuscript_project[2]}/manuscript-import"
    release = asyncio.Event()
    ready = [asyncio.Event(), asyncio.Event()]

    async def chunks(started):
        yield b"--draft-boundary\r\n"
        started.set()
        await release.wait()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url=str(client.base_url),
        cookies=client.cookies,
        headers=client.headers,
    ) as stalled:
        tasks = [
            asyncio.create_task(
                stalled.post(
                    f"{path}/preview",
                    content=chunks(started),
                    headers={
                        "Content-Type": "multipart/form-data; boundary=draft-boundary"
                    },
                )
            )
            for started in ready
        ]
        try:
            async with active_timeout(8):
                await asyncio.gather(*(started.wait() for started in ready))
                assert not app.state.manuscript_slots.locked()
                assert (await post_preview(client, path, "Working sample"))[
                    "kind"
                ] == "text"
        finally:
            release.set()
            answers = await asyncio.gather(*tasks)
        assert [answer.status_code for answer in answers] == [422, 422]


@pytest.mark.skipif(
    os.getenv("INKSTAGE_MANUSCRIPT_BENCHMARK") != "1", reason="opt-in import benchmark"
)
@pytest.mark.parametrize("word", [False, True])
async def test_large_manuscript_benchmark(client, manuscript_project, word):
    path = f"{manuscript_project[2]}/manuscript-import"
    text_run = (
        '<w:r><w:rPr><w:rFonts w:ascii="Sample"/><w:sz w:val="24"/></w:rPr>'
        "<w:t>一一一一一一一一一一</w:t></w:r>"
    )
    short_paragraph = (
        '<w:p><w:pPr><w:ind w:firstLine="480"/></w:pPr>' + text_run * 3 + "</w:p>"
    )
    source = "\n".join(
        f"Chapter {number}\n" + "\n".join(["一" * 30] * 250) for number in range(1, 101)
    )
    assert source.count("一") == 750_000
    payload = (
        document(
            "".join(
                paragraph(f"Chapter {n}") + short_paragraph * 250 for n in range(1, 101)
            )
        )
        if word
        else source
    )
    options = {"name": "sample.docx" if word else "sample.txt"}
    another = await create_project(client)
    root = f"/api/projects/{another}/scenes"
    scene = await client.post(root, json={"title": "Concurrent sample"})
    assert scene.status_code == 201, scene.text
    draft = f"{root}/{scene.json()['id']}/draft"
    started = perf_counter()
    initial = await client.put(draft, json={"revision": 0, "text": "Sample 0"})
    baseline = perf_counter() - started
    assert initial.status_code == 200, initial.text
    running = True
    phase = "preview"
    save_times = {"preview": [], "confirm": [], "remove": []}
    save_started = {name: asyncio.Event() for name in save_times}

    async def ticker():
        revision = 1
        while running:
            request_phase = phase
            started = perf_counter()
            save_started[request_phase].set()
            response = await client.put(
                draft, json={"revision": revision, "text": f"Sample {revision}"}
            )
            save_times[request_phase].append(perf_counter() - started)
            assert response.status_code == 200, response.text
            revision += 1
            await asyncio.sleep(0.01)

    tick = asyncio.create_task(ticker())
    trace = os.getenv("INKSTAGE_MANUSCRIPT_TRACE") == "1"
    if trace:
        tracemalloc.start()
    try:
        await wait_with_active_timeout(save_started[phase].wait(), 30)
        started = perf_counter()
        preview = await post_preview(client, path, payload, **options)
        preview_time = perf_counter() - started
        preview_peak = tracemalloc.get_traced_memory()[1] if trace else 0
        if trace:
            tracemalloc.reset_peak()
        phase = "confirm"
        await wait_with_active_timeout(save_started[phase].wait(), 30)
        started = perf_counter()
        confirmed = await client.post(
            path, files=files(payload, token=preview["token"], **options)
        )
        confirm_time = perf_counter() - started
        confirm_peak = tracemalloc.get_traced_memory()[1] if trace else 0
        assert confirmed.status_code == 201, confirmed.text
        assert len(confirmed.json()["scene_ids"]) == 100
        phase = "remove"
        await wait_with_active_timeout(save_started[phase].wait(), 30)
        started = perf_counter()
        removed = await client.delete(f"{path}/{confirmed.json()['import_id']}")
        remove_time = perf_counter() - started
        assert removed.status_code == 200, removed.text
        assert len(removed.json()["removed_scene_ids"]) == 100
    finally:
        if trace:
            tracemalloc.stop()
        running = False
        await tick
    longest = {name: max(times, default=0) for name, times in save_times.items()}
    peaks = (
        f" traced peaks={preview_peak / 1048576:.1f}/{confirm_peak / 1048576:.1f}MiB"
        if trace
        else ""
    )
    print(
        f"{options['name']}: preview={preview_time:.3f}s "
        f"confirm={confirm_time:.3f}s remove={remove_time:.3f}s{peaks}; "
        f"initial save={baseline:.3f}s; "
        + ", ".join(
            f"{name} saves={len(times)} max={longest[name]:.3f}s"
            for name, times in save_times.items()
        )
    )
    if not trace:
        assert all(save_times.values())
