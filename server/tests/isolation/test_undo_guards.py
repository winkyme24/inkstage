import ast
import inspect
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import JSON, Table, Uuid, true

from app.core.config import SERVER_DIR
from app.db.base import Base
from app.db.models import OutlineNode
from app.extensions.loader import _CORE_TABLES
from app.services.entities import EntityStore
from app.services.entity_data import MODELS, EntityContent
from app.services.manuscript_import.store import Receipt
from app.services.outline import OutlineStore
from app.services.outline_data import (
    OutlineCreate,
    OutlineMove,
    OutlinePatch,
    Placement,
)
from app.services.output_data import (
    ActRecord,
    LayoutMark,
    NovelLayoutSettings,
    ScreenplayLayoutSettings,
)
from app.services.projects import ProjectChildRepository, project_writer
from app.services.scene_data import SceneBrief
from tests.isolation.registry import UndoJsonColumn, extension_contributions
from tests.isolation.test_adoption_records import Configured
from tests.isolation.test_assist import configured as configured


def undo_foreign_keys(tables: Iterable[Table]) -> set[tuple[str, str, str, str]]:
    return {
        (table.name, fk.parent.name, fk.column.table.name, fk.column.name)
        for table in tables
        for fk in table.foreign_keys
        if fk.column.table.name in {"outline_nodes", "entities"}
    }


def undo_json_columns(tables: Iterable[Table]) -> set[tuple[str, str]]:
    return {
        (table.name, column.name)
        for table in tables
        for column in table.columns
        if column.type._type_affinity is JSON
    }


def assert_extension_json_classified(
    columns: set[tuple[str, str]],
    declarations: Mapping[tuple[str, str], UndoJsonColumn],
) -> None:
    missing = columns - declarations.keys()
    assert not missing, f"Undeclared extension JSON columns: {sorted(missing)}"
    stale = declarations.keys() - columns
    assert not stale, f"Unknown extension JSON columns: {sorted(stale)}"
    for column, declaration in declarations.items():
        label = ".".join(column)
        assert declaration.kind == "snapshot", (
            f"{label}: extension live references require an adoption undo hook"
        )
        assert declaration.reason.strip(), (
            f"{label}: extension snapshot requires a reason"
        )


def test_undo_classification_accounts_for_live_references() -> None:
    declarations = extension_contributions().undo_json_columns
    extension_tables = set(Base.metadata.tables.values()) - _CORE_TABLES
    assert {
        f"{table.name}.{column.name}"
        for table in _CORE_TABLES
        for column in table.columns
        if isinstance(column.type, Uuid)
        and column.name.endswith(
            ("node_id", "entity_id", "gap_id", "anchor_id", "card_id")
        )
        and not column.foreign_keys
        and not column.primary_key
    } == set()
    assert undo_foreign_keys(_CORE_TABLES) == {
        # The outline classifier keeps parents of surviving children.
        ("outline_nodes", "parent_id", "outline_nodes", "id"),
        ("outline_nodes", "owner_id", "outline_nodes", "owner_id"),
        ("outline_nodes", "project_id", "outline_nodes", "project_id"),
        # The append-only revision ledger follows the card's tombstone.
        ("entity_revisions", "entity_id", "entities", "id"),
        ("entity_revisions", "owner_id", "entities", "owner_id"),
        ("entity_revisions", "project_id", "entities", "project_id"),
        # The scene classifier uses live scenes' node links, places and cast.
        ("scenes", "place_id", "entities", "id"),
        ("scenes", "owner_id", "entities", "owner_id"),
        ("scenes", "project_id", "entities", "project_id"),
        ("scene_cast", "character_id", "entities", "id"),
        ("scene_cast", "owner_id", "entities", "owner_id"),
        ("scene_cast", "project_id", "entities", "project_id"),
        ("scene_nodes", "node_id", "outline_nodes", "id"),
        ("scene_nodes", "owner_id", "outline_nodes", "owner_id"),
        ("scene_nodes", "project_id", "outline_nodes", "project_id"),
    }
    assert {
        f"{table}.{column}" for table, column in undo_json_columns(_CORE_TABLES)
    } == {
        # Live references handled by classify_cards.
        "outline_nodes.entity_ids",
        "entities.data",
        "scenes.brief",
        # Reservation input sizes contain only integer counts.
        "actions.planned_input_sizes",
        # Archived snapshots and adoption bookkeeping tolerate missing targets.
        "entity_revisions.snapshot",
        "review_runs.options",
        "review_runs.prompt_versions",
        "review_runs.manifest",
        "review_runs.counts",
        "review_findings.refs",
        # Trash anchors guide restore and do not keep a live node in place.
        "outline_nodes.deletion",
        "assist_runs.anchor",
        "assist_runs.input",
        "assist_runs.options",
        "assist_runs.manifest",
        "assist_items.content",
        "assist_items.verification",
        "assist_adoptions.effects",
        "assist_adoptions.undo_report",
        "ideas.verification",
        "scene_versions.manifest",
        "scene_versions.parent_ids",
        "scene_drafts.parent_ids",
        # Layout marks, act records and import receipts reference only scenes.
        "output_layouts.marks",
        "output_layouts.act_records",
        "manuscript_receipts.data",
        "output_layouts.settings",
        # Configuration, text, labels and account audit have no live references.
        "audit_log.details",
        "credentials.tier_models",
        "entities.aliases",
        "entities.sources",
        "ideas.tags",
        "projects.settings",
        "projects.writing",
        "scene_versions.content",
    }
    extension_references = undo_foreign_keys(extension_tables)
    assert not extension_references, (
        f"Extension foreign keys to adoption undo targets require an undo hook: "
        f"{sorted(extension_references)}"
    )
    assert_extension_json_classified(undo_json_columns(extension_tables), declarations)


@pytest.mark.parametrize(
    ("columns", "declarations", "error"),
    [
        ({("x_sample_records", "snapshot")}, {}, "Undeclared extension JSON"),
        (
            set(),
            {("ideas", "tags"): UndoJsonColumn("snapshot", "Saved tags")},
            "Unknown extension JSON",
        ),
        (
            {("x_sample_records", "snapshot")},
            {("x_sample_records", "snapshot"): UndoJsonColumn("live_reference")},
            "require an adoption undo hook",
        ),
        (
            {("x_sample_records", "snapshot")},
            {("x_sample_records", "snapshot"): UndoJsonColumn("snapshot", " ")},
            "snapshot requires a reason",
        ),
    ],
)
def test_extension_undo_json_inventory_rejects_invalid_declarations(
    columns: set[tuple[str, str]],
    declarations: Mapping[tuple[str, str], UndoJsonColumn],
    error: str,
) -> None:
    with pytest.raises(AssertionError, match=error):
        assert_extension_json_classified(columns, declarations)


def uuid_paths(schema: dict[str, Any]) -> set[str]:
    definitions = schema.get("$defs", {})

    def visit(field: dict[str, Any], path: str, ancestors: frozenset[str]) -> set[str]:
        if field.get("format") == "uuid":
            return {path}
        if reference := field.get("$ref"):
            name = reference.rsplit("/", 1)[-1]
            if name in ancestors:
                return set()
            return visit(definitions[name], path, ancestors | {name})
        children = [
            (schema, f"{path}.{name}" if path else name)
            for name, schema in field.get("properties", {}).items()
        ]
        for key in ("anyOf", "oneOf", "allOf"):
            children.extend((schema, path) for schema in field.get(key, []))
        for key in ("items", "additionalProperties", "propertyNames"):
            if isinstance(inner := field.get(key), dict):
                children.append((inner, path))
        return set().union(*(visit(child, name, ancestors) for child, name in children))

    return visit(schema, "", frozenset())


def test_card_reference_fields_are_all_accounted_for() -> None:
    assert uuid_paths(SceneBrief.model_json_schema()) == {"pov_id", "extra_card_ids"}
    assert uuid_paths(LayoutMark.model_json_schema()) == {"scene_id"}
    assert not uuid_paths(NovelLayoutSettings.model_json_schema())
    assert not uuid_paths(ScreenplayLayoutSettings.model_json_schema())
    assert uuid_paths(ActRecord.model_json_schema()) == {
        "scene_id",
        "before.left",
        "before.right",
        "after.left",
        "after.right",
        "marks.scene_id",
        "marks.before.scene_id",
        "marks.after.scene_id",
        "import_restore.left.original.scene_id",
        "import_restore.left.remaining.scene_id",
        "import_restore.right.original.scene_id",
        "import_restore.right.remaining.scene_id",
        "import_restore.chapter_start",
        "import_offer.scene_id",
    }
    assert uuid_paths(Receipt.model_json_schema()) == {
        "changes.scene_id",
        "changes.other_scene_id",
        "changes.previous_scene_id",
        "changes.affected_scene_ids",
        "changes.original_mark.scene_id",
    }
    assert {
        kind: uuid_paths(model.model_json_schema()) for kind, model in MODELS.items()
    } == {
        "character": {"relations.entity_id"},
        "place": {"parent_place_id"},
        "item": {"initial_holder_id"},
        "faction": set(),
        "lore": set(),
    }


def updating_methods(store: type) -> set[str]:
    tree = ast.parse(inspect.getsource(store))
    fields = {"_nodes", "_entities", "_including_deleted"}

    def is_repository(value: ast.expr) -> bool:
        if isinstance(value, ast.IfExp):
            return is_repository(value.body) or is_repository(value.orelse)
        return (
            isinstance(value, ast.Attribute)
            and value.attr in fields
            and isinstance(value.value, ast.Name)
            and value.value.id == "self"
        )

    methods = set()
    for method in ast.walk(tree):
        if not isinstance(method, ast.AsyncFunctionDef):
            continue
        aliases = {
            target.id
            for assignment in ast.walk(method)
            if isinstance(assignment, ast.Assign) and is_repository(assignment.value)
            for target in assignment.targets
            if isinstance(target, ast.Name)
        }
        if any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr in {"update", "update_many", "soft_delete"}
            and (
                is_repository(call.func.value)
                or isinstance(call.func.value, ast.Name)
                and call.func.value.id in aliases
            )
            for call in ast.walk(method)
        ):
            methods.add(method.name)
    return methods


def test_revision_guard_accounts_for_existing_row_writes() -> None:
    assert updating_methods(OutlineStore) == {
        "update",
        "move",
        "undo_unplace",
        "apply_arranged",
        "restore_anchor",
        "restore_gap",
        "restore",
        # Visibility-only writes do not change content, state or place.
        "delete",
        "undo_remove_nodes",
        # Sibling renumbering preserves logical order and effective revisions.
        "_assign_orders",
    }
    assert updating_methods(EntityStore) == {
        "_save_revision",
        "delete",
        "undo_remove_cards",
    }


def test_active_adoption_effects_are_never_rewritten() -> None:
    writes = []
    for source in (SERVER_DIR / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"update", "update_many", "values"}
                and any(keyword.arg == "effects" for keyword in node.keywords)
            ):
                writes.append((source.name, node.lineno))
    assert not writes


class AliasedOutlineStore(OutlineStore):
    async def aliased_write(self, node_id: UUID) -> None:
        repo = self._nodes
        await repo.update(node_id, position=1)


def test_revision_guard_sees_locally_aliased_repository_writes() -> None:
    assert updating_methods(AliasedOutlineStore) == {"aliased_write"}


async def test_content_state_and_placement_writes_advance_revisions(
    configured: Configured,
) -> None:
    owner, project_id, _, ai = configured
    async with project_writer(ai.meter.write, owner, project_id) as (session, project):
        cards = EntityStore.from_project(session, project, locked=True)
        content = EntityContent(
            name="Card",
            kind="lore",
            provenance="invented",
            data={"content": "Original"},
        )
        card = await cards.create(content)
        edited = content.model_copy(update={"data": {"content": "Edited"}})
        card = await cards.replace(card, edited, None)
        assert card.revision == 2
        card = await cards.replace(card, content, None, restore=True)
        assert card.revision == 3
        await cards.delete(card.id)
        card = await cards.restore_deleted(card.id)
        assert card.revision == 4

        outline = OutlineStore(session, project, locked=True)
        node = await outline.create(OutlineCreate(title="Node"))
        node_id = node.id
        edits = (
            OutlinePatch(title="Edited"),
            OutlinePatch(body="Body"),
            OutlinePatch(purpose="Purpose"),
            OutlinePatch(pinned=True),
            OutlinePatch(entity_ids=[card.id]),
            OutlinePatch(state="open"),
        )
        for edit in edits:
            raw = node.revision
            await outline.restore_anchor(node_id, "rough", 1)
            node = await outline.get(node_id)
            assert (node.revision, node.same_as_revision) == (raw + 1, 1)
            node = await outline.update(node_id, edit)
            assert (node.revision, node.same_as_revision) == (raw + 2, None)

        raw = node.revision
        await outline.undo_unplace([(node_id, None, 1)])
        node = await outline.get(node_id)
        assert (node.revision, node.same_as_revision) == (raw + 1, 1)
        node = await outline.move(node_id, OutlineMove(parent_id=None))
        assert (node.revision, node.same_as_revision) == (raw + 2, None)

        await outline.restore_anchor(node_id, "open", 1)
        await outline.delete(node_id)
        tombstones = ProjectChildRepository(session, OutlineNode, project, true())
        assert (await tombstones.get(node_id)).revision == raw + 3
        await outline.restore_gap(node_id, Placement(), elsewhere=False)
        node = await outline.get(node_id)
        assert (node.revision, node.same_as_revision) == (raw + 3, 1)
        await outline.delete(node_id)
        await outline.restore_gap(node_id, None, elsewhere=True)
        node = await outline.get(node_id)
        assert (node.revision, node.same_as_revision) == (raw + 4, None)

        await outline.restore_anchor(node_id, "open", 1)
        await outline.delete(node_id)
        restored = (await outline.restore(node_id)).node
        assert (restored.revision, restored.same_as_revision) == (raw + 6, None)
