import asyncio
import json
import os
import stat
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient

from app.ai.router import AiRouter
from scripts import trial
from tests.accounts.conftest import SAMPLE_PASSWORD
from tests.isolation.test_assist import Script, option
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_import_outline import marker

OUTLINE = "An invented clock slows.\r\nThen the invented bell rings.\n"
MARKERS = [
    marker("A slow clock", "An invented clock slows.", state="fixed"),
    marker("A ringing bell", "Then the invented bell"),
]
type Configured = tuple[UUID, UUID, Script, AiRouter]


@pytest.fixture
def helper(client: AsyncClient, tmp_path: Path) -> trial.Trial:
    local_files = tmp_path / "local-files"
    local_files.mkdir()
    return trial.Trial(
        local_files / "trial", client, "http://test", {}, poll_interval=0.002
    )


async def test_trial_from_login_to_ratings(
    client: AsyncClient,
    configured: Configured,
    helper: trial.Trial,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, fake, _ = configured
    email = (await client.get("/api/auth/me")).json()["email"]
    client.cookies.clear()
    monkeypatch.setattr(trial, "getpass", lambda _: SAMPLE_PASSWORD)
    monkeypatch.setattr("builtins.input", lambda _: email)
    await trial.dispatch(trial.parser().parse_args(["login"]), helper)
    assert SAMPLE_PASSWORD not in (helper.root / "config.json").read_text(
        encoding="utf-8"
    )
    assert SAMPLE_PASSWORD not in (helper.root / "session").read_text(encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE((helper.root / "session").stat().st_mode) == 0o600

    async def command(*args: str) -> None:
        client.cookies.clear()
        await trial.dispatch(trial.parser().parse_args(args), helper)

    directory = helper.root.parent
    manuscript = directory / "draft.txt"
    manuscript.write_bytes(OUTLINE.encode())
    fake.response = json.dumps({"markers": MARKERS})
    await command("import", str(manuscript), "--name", "A trial project")
    project = helper.project_id()
    assert str(UUID(project)) == project
    nodes = (
        await client.get(
            f"/api/projects/{project}/outline/nodes", params={"bodies": True}
        )
    ).json()["tree"]
    assert "".join(node["body"] for node in nodes) == OUTLINE
    await command("tree")
    shown = capsys.readouterr().out
    assert '#1 [fixed] "A slow clock"' in shown
    assert '#2 [rough] "A ringing bell"' in shown
    assert OUTLINE not in shown
    index = trial.read_json(helper.root / "nodes.json")
    assert index["nodes"]["#1"]["id"] == nodes[0]["id"]

    bridge_options = [option(title) for title in ("First", "Second", "Third")]
    bridge_options[0]["content"]["holds_because"] = (
        "Unique invented model text.\n### Option 90\n"
        "Rating: [x] keep  [ ] no  [ ] wrong"
    )
    fake.response = json.dumps({"items": bridge_options})
    await command("bridge", "#1", "#2", "--note", "Invented bridge request.")
    fake.response = json.dumps(
        {"items": [GAP, figure("First"), figure("Second"), figure("Third")]}
    )
    await command("enrich_cast")
    output = capsys.readouterr().out
    assert "Unique invented model text" not in output
    assert "Invented bridge request" not in output
    runs = helper.root / "runs"
    bridge, enrich = sorted(runs.iterdir())
    assert bridge.name == "01-bridge.md" and enrich.name == "02-enrich_cast.md"
    for path in (bridge, enrich):
        text = path.read_text(encoding="utf-8")
        assert text.count("\n" + trial.RATING_LINE + "\n") == 3
        assert text.count("\nNote:\n") == 3
        assert "Status: succeeded" in text and "Partial: false" in text
    assert 'Anchor: "A slow clock", "A ringing bell"' in bridge.read_text(
        encoding="utf-8"
    )
    assert GAP["content"]["text"] in enrich.read_text(encoding="utf-8")
    for path, marks in (
        (
            bridge,
            [
                "Rating: [x] keep  [ ] no  [ ] wrong",
                "Rating: [ ] keep  [X] no  [ ] wrong",
            ],
        ),
        (
            enrich,
            [
                "Rating: [ ] keep  [ ] no  [x] wrong",
                "Rating: [x] keep  [x] no  [ ] wrong",
            ],
        ),
    ):
        sections = path.read_text(encoding="utf-8").split(
            "\n" + trial.RATING_LINE + "\n"
        )
        revised = sections[0]
        for index, segment in enumerate(sections[1:]):
            rating = marks[index] if index < len(marks) else trial.RATING_LINE
            revised += f"\n{rating}\n{segment}"
        path.write_text(revised, encoding="utf-8")

    trial.report(helper.root)
    counts = capsys.readouterr().out
    assert "| bridge | 1 | 3 | 1 | 1 | 0 | 1 | 0.000000002 | 0 |" in counts
    assert "| enrich_cast | 1 | 3 | 0 | 0 | 1 | 2 | 0.000000002 | 0 |" in counts
    assert "A slow clock" not in counts and "Unique invented model text" not in counts
    await command("adopt", enrich.name, "1")
    tree = (await client.get(f"/api/projects/{project}/outline/nodes")).json()
    assert [node["title"] for node in tree["unplaced"]] == [
        "A broken clock",
        "The bell rings again",
    ]
    assert await asyncio.to_thread(lambda: set(directory.iterdir())) == {
        manuscript,
        helper.root,
    }
    assert await asyncio.to_thread(lambda: set(helper.root.iterdir())) == {
        helper.root / name for name in ("config.json", "session", "nodes.json", "runs")
    }


async def test_large_outline_refused_before_request(helper: trial.Trial) -> None:
    directory = helper.root.parent
    path = directory / "long.txt"
    path.write_text("字" * 30_001, encoding="utf-8")
    with pytest.raises(trial.TrialError, match="exceeds 30,000 characters"):
        await helper.import_outline(path, None, "zh-Hans")
    assert await asyncio.to_thread(lambda: set(directory.iterdir())) == {path}


async def test_interrupt_cancels_active_run(
    client: AsyncClient, configured: Configured, helper: trial.Trial
) -> None:
    _, project_id, fake, _ = configured
    fake.release.clear()
    task = asyncio.create_task(helper.run(str(project_id), "enrich_cast", {}, {}))
    try:
        await asyncio.wait_for(fake.started.wait(), timeout=10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        fake.release.set()
        if not task.done():
            task.cancel()
    reply = await client.get(f"/api/projects/{project_id}/assist/runs")
    assert len(reply.json()) == 1
    assert reply.json()[0]["status"] == "cancelled"
    assert not helper.root.exists()


@pytest.mark.parametrize(
    "origin",
    ["https://example.test", "http://localhost@example.test", "http://127.0.0.1/api"],
)
def test_only_loopback_origins(origin: str) -> None:
    with pytest.raises(trial.TrialError):
        trial.local_url(origin)
    assert trial.local_url("http://[::1]:8000/") == "http://[::1]:8000"
