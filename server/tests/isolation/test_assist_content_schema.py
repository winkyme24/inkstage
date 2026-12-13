import json
from uuid import UUID

import pytest
from httpx import AsyncClient
from jsonschema import Draft202012Validator

from app.ai.router import AiRouter
from app.services.assist.runs import project_runs, run_items
from app.services.assist.tools import TOOLS
from tests.isolation.test_adoption import make_node
from tests.isolation.test_arrange import ordering, piece, run_arrange
from tests.isolation.test_assist import ANSWER, BODY, PREFIX, Script, enqueue, terminal
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_enrich_cast import GAP, figure
from tests.isolation.test_import_outline import import_result, marker
from tests.isolation.test_outline_assist_tools import options, run_tool
from tests.isolation.test_stress_test import finding

SCHEMAS = {
    "arrange": {"option": "Ordering"},
    "bridge": {"option": "OptionContent"},
    "enrich_cast": {"answer": "GapReading", "option": "FigureContent"},
    "flesh_out": {"option": "FleshOutContent"},
    "free_question": {"answer": "Answer", "option": "OptionContent"},
    "ground_emotion": {"option": "OptionContent"},
    "import_outline": {"option": "ImportedOutlineContent"},
    "justify": {"option": "JustifyContent"},
    "stress_test": {"finding": "FindingContent"},
}


def test_published_examples_cover_all_tools() -> None:
    assert SCHEMAS.keys() == TOOLS.keys()


@pytest.mark.parametrize("tool", SCHEMAS)
async def test_stored_items_match_published_schemas(
    client: AsyncClient, configured: tuple[UUID, UUID, Script, AiRouter], tool: str
) -> None:
    owner, project, fake, ai = configured
    if tool == "import_outline":
        _, detail, _ = await import_result(
            client, configured, "The opening beat.", [marker("Opening", "The opening")]
        )
    elif tool == "arrange":
        node = await make_node(client, project, "Sample piece", unplaced=True)
        _, detail = await run_arrange(client, configured, [ordering([piece(node)])])
    elif tool in {"bridge", "justify", "ground_emotion", "flesh_out"}:
        node = await make_node(
            client, project, "Sample node", purpose="A sample purpose"
        )
        anchor = {"after_id": node} if tool == "bridge" else {"node_id": node}
        _, detail = await run_tool(client, configured, tool, anchor, options(tool))
    else:
        inputs = {}
        if tool == "enrich_cast":
            items = [GAP, figure("Sample figure")]
        elif tool == "stress_test":
            node = await make_node(client, project, "Sample node")
            items = [finding(node)]
        else:
            inputs = {**BODY["input"], "want_options": True}
            items = [ANSWER, *options(tool)]
        fake.response = json.dumps({"items": items})
        run = await enqueue(client, project, tool=tool, input=inputs)
        detail = await terminal(
            client, f"{PREFIX.format(project_id=project)}/{run['id']}"
        )

    assert detail["status"] == "succeeded", detail
    async with ai.meter.read() as session:
        stored = await project_runs(session, owner, project).get(UUID(detail["id"]))
        items = await run_items(session, stored).list(limit=None)
    expected = SCHEMAS[tool]
    assert {item.kind for item in items} == expected.keys()
    document = (await client.get("/openapi.json")).json()
    for item in items:
        validator = Draft202012Validator(
            {
                "components": document["components"],
                "$ref": f"#/components/schemas/{expected[item.kind]}",
            },
            format_checker=Draft202012Validator.FORMAT_CHECKER,
        )
        validator.validate(item.content)
        if tool == "enrich_cast" and item.kind == "option":
            assert item.content["nodes"][0]["entity_ids"] == ["new:0"]
