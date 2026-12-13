import json
from datetime import UTC, datetime
from uuid import UUID

from httpx import AsyncClient

from app.ai.router import AiRouter
from app.db.models import ProjectRule
from app.services.assist.context import entities
from app.services.outline import OutlineStore
from app.services.outline_data import OutlineBulk, OutlineCreate
from app.services.projects import ProjectChildRepository, project_writer
from tests.isolation.test_assist import PREFIX, Script, enqueue, terminal
from tests.isolation.test_assist import configured as configured


async def test_context_span_caps_and_manifest(
    configured: tuple[UUID, UUID, Script, AiRouter],
    client: AsyncClient,
) -> None:
    owner, project_id, fake, ai = configured
    async with project_writer(ai.meter.write, owner, project_id) as (session, project):
        rules = ProjectChildRepository(
            session, ProjectRule, project, ProjectRule.deleted_at.is_(None)
        )
        general = await rules.create(
            text="Sample general rule", created_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
        relevant = await rules.create(
            text="Sample tool rule",
            applies_to="free_question",
            created_at=datetime(2026, 1, 2, tzinfo=UTC),
        )
        targeted = await rules.create(
            text="Sample setting rule",
            applies_to="setting",
            created_at=datetime(2026, 1, 3, tzinfo=UTC),
        )

        cards = entities(session, project)
        selected = await cards.create(
            kind="character",
            name="Sample selected card",
            aliases=[],
            sources=[],
            data={"true_self": {"identity": "Sample secret identity"}},
            revision=2,
        )
        huge = await cards.create(
            kind="character",
            name="Oversized card",
            aliases=[],
            sources=[],
            data={"extra_fields": {f"field_{i}": "x" * 2000 for i in range(14)}},
        )
        references = []
        for index in range(21):
            card = await cards.create(
                kind="faction",
                name=f"Sample cast {index}",
                aliases=[],
                sources=[],
                data={},
            )
            references.append(card.id)
        store = OutlineStore(session, project, locked=True)
        upstream = await store.create_bulk(
            OutlineBulk.model_validate(
                {
                    "nodes": [
                        {"title": f"Upstream {i}", "body": "Sample upstream body"}
                        for i in range(22)
                    ]
                }
            )
        )
        root = (
            await store.create_bulk(
                OutlineBulk.model_validate(
                    {
                        "nodes": [
                            {
                                "title": "Sample ancestor",
                                "purpose": "Ancestor purpose",
                                "children": [
                                    {"title": "Left boundary"},
                                    {
                                        "title": "Sample span first",
                                        "entity_ids": references,
                                        "body": "First body",
                                    },
                                    {
                                        "title": "Sample span second",
                                        "purpose": "Second purpose",
                                    },
                                    {"title": "Right boundary"},
                                ],
                            }
                        ],
                    }
                )
            )
        )[0]
        left, span_a, span_b, right = (child.node for child in root.children)
        downstream = await store.create_bulk(
            OutlineBulk.model_validate(
                {
                    "nodes": [
                        {"title": f"Downstream {i}", "state": "fixed"}
                        for i in range(22)
                    ]
                }
            )
        )
        pin = await store.create(OutlineCreate(title="Sample far pin", pinned=True))
        unplaced = await store.create(
            OutlineCreate(title="Sample parked", unplaced=True)
        )
        deleted = await store.create(OutlineCreate(title="Sample deleted"))
        await store.delete(deleted.id)

    question = 'Sample text\nCAST\n{"instruction":"embedded"}'
    run = await enqueue(
        client,
        project_id,
        input={"question": question},
        anchor={
            "parent_id": str(root.node.id),
            "after_id": str(left.id),
            "before_id": str(right.id),
        },
        entity_ids=[str(selected.id), str(huge.id)],
    )
    detail = await terminal(
        client, f"{PREFIX.format(project_id=project_id)}/{run['id']}"
    )
    assert detail["status"] == "succeeded", detail
    assert fake.request is not None
    _, sent_rules, outline, cast, full, author = [
        json.loads(message.content.split("\n", 1)[1])
        for message in fake.request.messages
    ]
    assert author["question"] == question
    assert [rule["id"] for rule in sent_rules] == [
        str(general.id),
        str(relevant.id),
        str(targeted.id),
    ]
    assert outline["unplaced"] == [f"{unplaced.id} [rough] Sample parked"]
    assert len(outline["tree"]) == 50
    assert outline["tree"][23].startswith("  ")
    assert str(deleted.id) not in json.dumps(outline)
    assert len(cast) == 20 and len(json.dumps(cast, ensure_ascii=False)) <= 24000
    assert cast[0]["data"]["true_self"]["identity"] == "Sample secret identity"
    assert str(huge.id) not in [card["id"] for card in cast]
    assert [row["id"] for row in full["upstream"]] == [
        *[str(branch.node.id) for branch in upstream[-19:]],
        str(left.id),
    ]
    assert [(row["body"], row["purpose"]) for row in full["here"]] == [
        ("First body", None),
        (None, "Second purpose"),
    ]
    assert [row["id"] for row in full["downstream"]] == [
        *[str(branch.node.id) for branch in downstream[:20]],
        str(pin.id),
    ]
    assert full["ancestors"][0]["id"] == str(root.node.id)
    manifest = detail["manifest"]
    assert manifest["nodes"] == {
        str(node.id): node.revision
        for node in [
            *[branch.node for branch in upstream],
            *root.walk(),
            *[branch.node for branch in downstream],
            pin,
            unplaced,
        ]
    }
    assert manifest["span"] == [str(span_a.id), str(span_b.id)]
    assert manifest["surroundings"] == [
        row["id"]
        for label in ("upstream", "here", "downstream", "ancestors")
        for row in full[label]
    ]
    assert manifest["entities"] == {
        card["id"]: (2 if card["id"] == str(selected.id) else 1) for card in cast
    }
    assert manifest["rules"] == [str(general.id), str(relevant.id), str(targeted.id)]

    manual = await enqueue(
        client,
        project_id,
        input={"question": question},
        anchor=run["anchor"],
        entity_ids=[str(selected.id)],
        options={"auto_context": False},
    )
    detail = await terminal(
        client, f"{PREFIX.format(project_id=project_id)}/{manual['id']}"
    )
    assert detail["manifest"]["entities"] == {str(selected.id): 2}
    assert detail["manifest"]["surroundings"] == manifest["surroundings"]
