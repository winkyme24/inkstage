import asyncio
import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.ai.router import AiRouter
from scripts import trial
from tests.async_wait import wait_with_active_timeout
from tests.isolation.test_assist import Script
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_import_outline import marker
from tests.isolation.test_outline_assist_tools import options
from tests.test_identities import IsolationIdentity

OUTLINE = "An invented clock slows.\r\nThen the invented bell rings.\n"
MARKERS = [
    marker("A slow clock", "An invented clock slows.", state="fixed"),
    marker("A ringing bell", "Then the invented bell"),
]
type Configured = tuple[UUID, UUID, Script, AiRouter]


@pytest.fixture
def local_handoff_stub(app: FastAPI, client: AsyncClient) -> None:
    if not isinstance(app.state.identity, IsolationIdentity):
        pytest.skip(
            "The launcher handoff stub requires the built-in isolation identity"
        )

    @app.post("/api/local/session")
    async def session(data: dict[str, str]) -> dict[str, str]:
        assert data == {"token": "sample-launch-handoff"}
        return {"session_key": "sample-session-key"}


async def test_interactive_trial(
    local_handoff_stub: None,
    client: AsyncClient,
    configured: Configured,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, fake, _ = configured

    local_files = tmp_path / "local-files"
    local_files.mkdir()
    out = trial.output_directory(local_files / "output")
    source = local_files / "draft.txt"
    source.write_bytes(OUTLINE.encode())
    bridge = options("bridge")
    bridge[0]["content"]["holds_because"] = "An invented bridge explanation."
    justify = options("justify")
    enrich = [GAP, figure("First"), figure("Second"), figure("Third")]
    results = {
        "import_outline": {"markers": MARKERS},
        "bridge": {"items": bridge},
        "justify": {"items": justify},
        "enrich_cast": {"items": enrich},
    }
    submitted: list[dict] = []
    adopted: list[dict] = []
    checked_snapshot = False

    async def capture(request: httpx.Request) -> None:
        assert request.headers["Accept-Language"] == "zh-CN"
        if request.method == "POST" and request.url.path.endswith("/assist/runs"):
            data = json.loads(request.content)
            submitted.append(data)
            fake.response = json.dumps(results[data["tool"]])
        elif request.method == "POST" and request.url.path.endswith("/adopt"):
            adopted.append(json.loads(request.content))

    client.event_hooks["request"].append(capture)
    script = iter(
        [
            "2",
            "Invented trial project",
            str(source),
            "y",
            "1",
            "1",
            "2",
            "",
            "1",
            "节奏顺畅",
            "2",
            "",
            "3",
            "",
            "",
            "2",
            "1",
            "The invented clock must stop.",
            "1",
            "",
            "1",
            "",
            "2",
            "",
            "",
            "4",
            "1",
            "",
            "3",
            "",
            "2",
            "",
            "2",
            "",
            "1",
            "5",
            "6",
        ]
    )

    def answer(prompt: str) -> str:
        nonlocal checked_snapshot
        if prompt.startswith("采纳这个切分"):
            assert not adopted
            assert "A slow clock" in capsys.readouterr().out
        if prompt.startswith("评分") and len(submitted) == 2 and not checked_snapshot:
            summary = next(out.glob("trial-summary-*.md")).read_text(encoding="utf-8")
            assert "3 | 0 | 0 | 0 | 3 |" in summary
            checked_snapshot = True
        return next(script)

    monkeypatch.setattr("builtins.input", answer)
    try:
        await trial.Trial(client, out, poll_interval=0.002).session(
            "sample-launch-handoff"
        )
    finally:
        client.event_hooks["request"].remove(capture)

    assert next(script, None) is None
    assert checked_snapshot
    shown = capsys.readouterr().out
    assert '[1] "A slow clock"' in shown
    assert "An invented bridge explanation." in shown
    assert "为何发生" in shown and "为何持续" in shown
    assert shown.index(GAP["content"]["text"]) < shown.index("An invented horologist")
    assert [entry["tool"] for entry in submitted] == list(results)
    assert len(adopted) == 2
    assert "".join(node["body"] for node in adopted[0]["nodes"]) == OUTLINE
    assert adopted[1]["cards"][0]["name"] == "First"

    [summary] = await asyncio.to_thread(lambda: list(out.iterdir()))
    assert summary.name.startswith("trial-summary-") and summary.suffix == ".md"
    report = summary.read_text(encoding="utf-8")
    assert "| import_outline | 1 | 1 | 0 | 0 | 0 | 1 | 0.000000002 | 0 |" in report
    assert "| bridge | 1 | 3 | 1 | 1 | 1 | 0 | 0.000000002 | 0 |" in report
    assert "| justify | 1 | 3 | 2 | 1 | 0 | 0 | 0.000000002 | 0 |" in report
    assert "| enrich_cast | 1 | 3 | 0 | 2 | 1 | 0 | 0.000000002 | 0 |" in report
    assert "节奏顺畅" in report
    for private in (
        *OUTLINE.splitlines(),
        "A slow clock",
        "A ringing bell",
        "Invented trial project",
        "An invented bridge explanation.",
        "A broken clock",
        "The receipt is taken away.",
        "The invented clock must stop.",
        GAP["content"]["text"],
        "sample-launch-handoff",
        "sample-session-key",
    ):
        assert private not in report
    assert await asyncio.to_thread(lambda: set(local_files.iterdir())) == {source, out}


async def test_adoption_retries_only_after_author_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["Origin"] == "http://test"
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(
                409,
                json={
                    "error": {
                        "code": "assist.outline_changed",
                        "message": "周围脉络已经变化。",
                    }
                },
            )
        return httpx.Response(201, json={})

    def confirm_retry(prompt: str) -> str:
        assert "接受" in prompt and len(requests) == 1
        return "y"

    monkeypatch.setattr("builtins.input", confirm_retry)
    async with AsyncClient(
        transport=httpx.MockTransport(respond), base_url="http://test"
    ) as client:
        helper = trial.Trial(client, tmp_path)
        await helper.adopt(
            str(UUID(int=1)),
            {"id": str(UUID(int=2))},
            {"id": str(UUID(int=3)), "content": {"nodes": [{"title": "Invented"}]}},
        )
    assert requests == [
        {"nodes": [{"title": "Invented"}]},
        {"nodes": [{"title": "Invented"}], "accept_changes": True},
    ]


async def test_interrupt_cancels_active_run(
    client: AsyncClient, configured: Configured, tmp_path: Path
) -> None:
    _, project_id, fake, _ = configured
    fake.release.clear()
    helper = trial.Trial(client, tmp_path / "output", poll_interval=0.002)
    helper.summary = trial.Summary(tmp_path / "output")
    task = asyncio.create_task(helper.run(str(project_id), "enrich_cast", {}, {}))
    try:
        await wait_with_active_timeout(fake.started.wait(), 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        fake.release.set()
        if not task.done():
            task.cancel()
    runs = await client.get(f"/api/projects/{project_id}/assist/runs")
    assert [run["status"] for run in runs.json()] == ["cancelled"]
    summary = helper.summary.path.read_text(encoding="utf-8")
    assert "失败（failed）（cancelled）" in summary


def test_reject_output_inside_repository() -> None:
    for path in (trial.REPOSITORY, trial.REPOSITORY / "local-trial"):
        with pytest.raises(trial.TrialError, match="仓库之外"):
            trial.output_directory(path)


def test_reject_oversized_outline(tmp_path: Path) -> None:
    source = tmp_path / "draft.txt"
    source.write_text("字" * 30_001, encoding="utf-8")
    with pytest.raises(trial.TrialError, match="30,000 字符"):
        trial.read_outline(source)


def test_one_ended_bridge_and_missing_purpose(monkeypatch: pytest.MonkeyPatch) -> None:
    nodes = [{"id": "node", "position": 1, "parent_id": None, "purpose": None}]
    replies = iter(["", "1", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    anchor, inputs = trial.tool_inputs("bridge", nodes)
    assert anchor == {"parent_id": None, "after_id": None, "before_id": "node"}
    assert inputs == {}
    monkeypatch.setattr("builtins.input", lambda _: "1")
    with pytest.raises(trial.TrialError, match="没有填写作用"):
        trial.tool_inputs("ground_emotion", nodes)
