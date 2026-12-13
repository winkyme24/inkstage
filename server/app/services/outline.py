from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import case, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, load_only

from app.core.errors import AppError
from app.core.ownership import read_from_visible
from app.db.base import utc_now
from app.db.models.assist import AssistAdoption
from app.db.models.entities import Entity
from app.db.models.outline import OutlineNode
from app.db.models.projects import Project
from app.db.models.scenes import Scene, SceneNode
from app.services.assist.adoption_records import AdoptionEffects, project_adoptions
from app.services.entity_data import invalid_field
from app.services.outline_data import (
    MAX_DEPTH,
    BulkNode,
    NodeFields,
    OutlineBulk,
    OutlineCreate,
    OutlineMove,
    OutlinePatch,
    Placement,
    State,
)
from app.services.outline_order import (
    MAX_POSITION as MAX_POSITION,
)
from app.services.outline_order import (
    POSITION_GAP as POSITION_GAP,
)
from app.services.outline_order import (
    plan_arranged_positions,
    plan_unplaced_append,
    positions_between,
    reserved_orders,
    unplaced_key,
)
from app.services.outline_trash import (
    deletion_group,
    restorable_nodes,
    restore_placement,
    sibling_anchors,
)
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)

ORDER_WRITE_BATCH = 250
PLACEMENT_WRITE_BATCH = 150


@dataclass
class OutlineBranch:
    node: OutlineNode
    children: list["OutlineBranch"] = field(default_factory=list)

    def walk(self) -> Iterator[OutlineNode]:
        yield self.node
        for child in self.children:
            yield from child.walk()


@dataclass
class NewOutlineNode:
    data: NodeFields
    parent_id: UUID | None
    position: int | None
    path: str
    created_at: datetime | None = None
    unplaced_order: int | None = None
    id: UUID = field(default_factory=uuid4, init=False)


def node_values(data: NodeFields) -> dict[str, object]:
    return {
        "title": data.title,
        "body": data.body,
        "purpose": data.purpose,
        "state": data.state,
        "pinned": data.pinned,
        "entity_ids": [str(value) for value in data.entity_ids],
    }


def deleted_branches(nodes: list[OutlineNode]) -> list[OutlineBranch]:
    branches = {node.id: OutlineBranch(node) for node in nodes}
    roots = []
    for branch in branches.values():
        parent = branches.get(branch.node.parent_id) if branch.node.parent_id else None
        if parent is not None and deletion_group(parent.node) == deletion_group(
            branch.node
        ):
            parent.children.append(branch)
        else:
            roots.append(branch)
    for branch in branches.values():
        branch.children.sort(
            key=lambda child: (child.node.position or 0, child.node.id)
        )
    return roots


def outline_branches(
    nodes: Iterable[OutlineNode], *, allow_orphans: bool = False
) -> dict[UUID, OutlineBranch]:
    branches = {node.id: OutlineBranch(node) for node in nodes}
    for branch in branches.values():
        if branch.node.parent_id is None:
            continue
        parent = branches.get(branch.node.parent_id)
        if parent is not None:
            parent.children.append(branch)
        elif not allow_orphans:
            raise RuntimeError("Live outline node has no live parent")
    return branches


def outline_tree(
    nodes: Iterable[OutlineNode], *, allow_orphans: bool = False
) -> tuple[list[OutlineBranch], list[OutlineBranch]]:
    roots: list[OutlineBranch] = []
    unplaced: list[OutlineBranch] = []
    branches = outline_branches(nodes, allow_orphans=allow_orphans)
    for branch in branches.values():
        node = branch.node
        if node.position is None:
            unplaced.append(branch)
        elif node.parent_id not in branches:
            roots.append(branch)
    unplaced.sort(key=lambda branch: unplaced_key(branch.node))
    return roots, unplaced


class OutlineStore:
    def __init__(
        self, session: AsyncSession, project: Project, *, locked: bool = False
    ) -> None:
        self._project = project
        self._nodes = ProjectChildRepository(
            session, OutlineNode, project, OutlineNode.deleted_at.is_(None)
        )
        self._entities = ProjectChildRepository(
            session, Entity, project, Entity.deleted_at.is_(None)
        )
        self._including_deleted = ProjectChildRepository(
            session, OutlineNode, project, true()
        )
        self._adoptions = project_adoptions(session, project.owner_id, project.id)
        self._locked = locked

    @classmethod
    async def for_project(
        cls, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> "OutlineStore":
        project = await project_repository(session, owner).get(project_id)
        return cls(session, project)

    def _require_lock(self) -> None:
        if not self._locked or not self._nodes.session.in_transaction():
            raise RuntimeError("Outline writes require a project lock")

    async def get(self, node_id: UUID) -> OutlineNode:
        return await self._nodes.get(node_id)

    async def resolve_scene_links(
        self, nodes: Iterable[OutlineNode]
    ) -> dict[UUID, list[UUID]]:
        identifiers = {node.id for node in nodes if node.deleted_at is None}
        if not identifiers:
            return {}
        session, project = self._nodes.session, self._project
        link = ProjectChildRepository(session, SceneNode, project, true())
        scene = ProjectChildRepository(
            session, Scene, project, Scene.deleted_at.is_(None)
        )
        rows = await read_from_visible(
            session,
            lambda links, scenes: (
                select(links.c.node_id, scenes.c.id)
                .join(scenes, scenes.c.id == links.c.scene_id)
                .order_by(scenes.c.narrative_pos.asc().nulls_last(), scenes.c.id.asc())
            ),
            link.visible_rows(SceneNode.node_id.in_(identifiers)),
            scene.visible_rows(),
        )
        result: dict[UUID, list[UUID]] = {}
        for node_id, scene_id in rows:
            result.setdefault(cast(UUID, node_id), []).append(cast(UUID, scene_id))
        return result

    async def node_titles(self, ids: set[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        rows = await read_from_visible(
            self._nodes.session,
            lambda nodes: select(nodes.c.id, nodes.c.title),
            self._nodes.visible_rows(OutlineNode.id.in_(ids)),
        )
        titles: dict[UUID, str] = {}
        for identifier, title in rows:
            assert isinstance(identifier, UUID) and isinstance(title, str)
            titles[identifier] = title
        return titles

    async def _for_edit(self, node_id: UUID, revision: int | None) -> OutlineNode:
        self._require_lock()
        node = await self.get(node_id)
        if revision is not None and revision != node.revision:
            raise AppError(
                "revision_conflict", 409, {"current_revision": node.revision}
            )
        return node

    async def list_nodes(
        self, *, origin_item_id: UUID | None = None
    ) -> list[OutlineNode]:
        return await self._nodes.list(
            limit=None,
            extra=(OutlineNode.origin_item_id == origin_item_id,)
            if origin_item_id is not None
            else (),
            order_by=(OutlineNode.position.asc(), OutlineNode.id.asc()),
        )

    async def trash(self) -> list[OutlineBranch]:
        nodes, _ = await restorable_nodes(self._including_deleted)
        return deleted_branches(nodes)

    async def has_origin(self, item_id: UUID) -> bool:
        return bool(
            await self._nodes.list(
                limit=1, extra=(OutlineNode.origin_item_id == item_id,)
            )
        )

    async def _find_entities(self, ids: set[UUID]) -> dict[str, Entity]:
        if not ids:
            return {}
        # Very large outlines can exceed the database's bind parameter limit.
        rows = await self._entities.list(
            limit=None, extra=(Entity.id.in_(ids),) if len(ids) <= 900 else ()
        )
        return {str(row.id): row for row in rows if row.id in ids}

    async def resolve_entities(self, nodes: Iterable[OutlineNode]) -> dict[str, Entity]:
        return await self._find_entities(
            {UUID(value) for n in nodes for value in n.entity_ids}
        )

    async def _validate_entities(
        self, ids: list[UUID], existing: Iterable[str] = (), *, path: str = "body"
    ) -> None:
        retained = set(existing)
        new_ids = {value for value in ids if str(value) not in retained}
        known = await self._find_entities(new_ids)
        for index, value in enumerate(ids):
            if value in new_ids and str(value) not in known:
                raise invalid_field(f"{path}.entity_ids.{index}", "reference_missing")

    async def _parent_depth(
        self, parent_id: UUID | None, moving: UUID | None = None
    ) -> int:
        depth = 0
        seen = {moving} if moving is not None else set()
        while parent_id is not None:
            if parent_id in seen:
                raise invalid_field("body.parent_id", "outline_cycle")
            seen.add(parent_id)
            try:
                parent = await self.get(parent_id)
            except AppError as exc:
                if exc.code != "not_found":
                    raise
                raise invalid_field("body.parent_id", "reference_missing") from None
            if parent.position is None:
                raise invalid_field("body.parent_id", "outline_parent_unplaced")
            depth += 1
            parent_id = parent.parent_id
        return depth

    async def _position(self, placement: Placement, moving: UUID | None = None) -> int:
        return (await self._positions(placement, 1, moving=moving))[0]

    async def _positions(
        self, placement: Placement, count: int, *, moving: UUID | None = None
    ) -> list[int]:
        if not count:
            return []
        criteria = [
            OutlineNode.parent_id == placement.parent_id,
            OutlineNode.position.is_not(None),
        ]
        if moving is not None:
            criteria.append(OutlineNode.id != moving)
        siblings = await self._nodes.list(
            limit=None,
            extra=tuple(criteria),
            order_by=(OutlineNode.position.asc(), OutlineNode.id.asc()),
        )
        anchor = placement.after_id or placement.before_id
        index = len(siblings)
        if anchor is not None:
            for index, sibling in enumerate(siblings):
                if sibling.id == anchor:
                    index += int(placement.after_id is not None)
                    break
            else:
                key = "after_id" if placement.after_id is not None else "before_id"
                raise invalid_field(f"body.{key}", "reference_missing")

        lower = siblings[index - 1].position if index else 0
        assert lower is not None
        upper = siblings[index].position if index < len(siblings) else None
        if (positions := positions_between(lower, upper, count)) is not None:
            return positions

        await self._assign_orders(
            OutlineNode.position,
            {
                sibling.id: i * POSITION_GAP
                for i, sibling in enumerate(siblings, start=1)
                if sibling.position != i * POSITION_GAP
            },
            updated_at=utc_now(),
        )
        lower = index * POSITION_GAP
        positions = positions_between(
            lower, None if upper is None else lower + POSITION_GAP, count
        )
        assert positions is not None
        return positions

    async def _next_unplaced_order(
        self, *, count: int = 1, moving: UUID | None = None
    ) -> int:
        self._require_lock()
        nodes = await self._nodes.list(
            limit=None, extra=(OutlineNode.position.is_(None),)
        )
        records = await self._adoptions.list(
            limit=None,
            extra=(AssistAdoption.undone_at.is_(None),),
            options=(load_only(AssistAdoption.effects, raiseload=True),),
        )
        reserved = reserved_orders(
            piece
            for row in records
            for piece in AdoptionEffects.model_validate(row.effects).pieces_placed
        )
        first, assigned = plan_unplaced_append(
            {node.id: node.unplaced_order for node in nodes if node.id != moving},
            reserved,
            count,
        )
        await self.assign_unplaced_orders(assigned)
        return first

    async def _create_at(
        self,
        data: NodeFields,
        parent_id: UUID | None,
        position: int | None,
        *,
        unplaced_order: int | None = None,
    ) -> OutlineNode:
        await self._validate_entities(data.entity_ids)
        return await self._nodes.create(
            parent_id=parent_id,
            position=position,
            unplaced_order=unplaced_order,
            **node_values(data),
        )

    async def create(self, data: OutlineCreate) -> OutlineNode:
        self._require_lock()
        if data.unplaced:
            return await self._create_at(
                data, None, None, unplaced_order=await self._next_unplaced_order()
            )
        if await self._parent_depth(data.parent_id) >= MAX_DEPTH:
            raise invalid_field("body.parent_id", "outline_too_deep")
        return await self._create_at(data, data.parent_id, await self._position(data))

    async def create_imported(self, nodes: list[NewOutlineNode]) -> None:
        """Insert a bundle's validated graph in parent-first order."""
        self._require_lock()
        await self._insert_nodes(nodes, None)

    async def _insert_nodes(
        self, nodes: list[NewOutlineNode], origin_item_id: UUID | None
    ) -> list[OutlineNode]:
        known = await self._find_entities(
            {identifier for row in nodes for identifier in row.data.entity_ids}
        )
        values = []
        for row in nodes:
            for index, identifier in enumerate(row.data.entity_ids):
                if str(identifier) not in known:
                    raise invalid_field(
                        f"{row.path}.entity_ids.{index}", "reference_missing"
                    )
            values.append(
                {
                    **node_values(row.data),
                    "created_at": row.created_at or utc_now(),
                    "id": row.id,
                    "parent_id": row.parent_id,
                    "position": row.position,
                    "origin_item_id": origin_item_id,
                    "unplaced_order": row.unplaced_order,
                }
            )
        return await self._nodes.create_many(values)

    async def update(
        self, node_id: UUID, data: OutlinePatch, *, revision: int | None = None
    ) -> OutlineNode:
        node = await self._for_edit(node_id, revision)
        changes = data.model_dump(mode="json", exclude_unset=True, exclude={"revision"})
        if data.entity_ids is not None:
            await self._validate_entities(data.entity_ids, node.entity_ids)
        if not any(getattr(node, field) != value for field, value in changes.items()):
            return node
        return await self._nodes.update(
            node_id,
            revision=node.revision + 1,
            same_as_revision=None,
            updated_at=utc_now(),
            **changes,
        )

    async def _descendant_levels(self, node_id: UUID) -> AsyncIterator[list[UUID]]:
        parents = [node_id]
        seen = {node_id}
        while parents:
            parents = [
                child.id
                for batch in batched(parents, 800)
                for child in await self._nodes.list(
                    limit=None,
                    extra=(OutlineNode.parent_id.in_(batch),),
                    options=(load_only(OutlineNode.id, raiseload=True),),
                )
            ]
            if not parents:
                return
            if seen.intersection(parents):
                raise RuntimeError("Live outline contains a cycle")
            seen.update(parents)
            yield parents

    async def _subtree_height(self, node_id: UUID) -> int:
        height = 1
        async for _ in self._descendant_levels(node_id):
            height += 1
        return height

    async def move(
        self, node_id: UUID, data: OutlineMove, *, revision: int | None = None
    ) -> OutlineNode:
        node = await self._for_edit(node_id, revision)
        height = await self._subtree_height(node_id)
        position = None
        unplaced_order = None
        if data.unplace:
            if height > 1:
                raise invalid_field("body.unplace", "outline_has_children")
            unplaced_order = await self._next_unplaced_order(moving=node_id)
        else:
            depth = await self._parent_depth(data.parent_id, node_id)
            if depth + height > MAX_DEPTH:
                raise invalid_field("body.parent_id", "outline_too_deep")
            position = await self._position(data, moving=node_id)
        return await self._nodes.update(
            node_id,
            parent_id=data.parent_id,
            position=position,
            unplaced_order=unplaced_order,
            updated_at=utc_now(),
            revision=node.revision + 1,
            same_as_revision=None,
        )

    async def delete(
        self, node_id: UUID, *, revision: int | None = None, for_adoption: bool = False
    ) -> None:
        root = await self._for_edit(node_id, revision)
        deletion: dict[str, str | None] = {"kind": "assist_gap"}
        root_deletion = deletion
        if not for_adoption:
            deletion = {"batch": str(uuid4())}
            siblings = (
                await self._nodes.list(
                    limit=None,
                    extra=(
                        OutlineNode.parent_id == root.parent_id,
                        OutlineNode.position.is_not(None),
                    ),
                    order_by=(OutlineNode.position.asc(), OutlineNode.id.asc()),
                    options=(
                        load_only(
                            OutlineNode.id,
                            OutlineNode.parent_id,
                            OutlineNode.position,
                            raiseload=True,
                        ),
                    ),
                )
                if root.position is not None
                else []
            )
            root_deletion = deletion | sibling_anchors(root, siblings)
        descendants = [
            identifier
            async for level in self._descendant_levels(node_id)
            for identifier in level
        ]
        now = utc_now()
        await self._nodes.soft_delete(
            node_id, deleted_at=now, updated_at=now, deletion=root_deletion
        )
        await self._nodes.update_many(
            descendants,
            deleted_at=now,
            updated_at=now,
            deletion=deletion,
        )

    async def restore(self, node_id: UUID) -> OutlineBranch:
        self._require_lock()
        nodes, retained_gaps = await restorable_nodes(self._including_deleted)
        subtree = next(
            (branch for branch in deleted_branches(nodes) if branch.node.id == node_id),
            None,
        )
        if subtree is None:
            raise AppError("not_found", 404)
        root = subtree.node
        placement, position = None, None
        if node_id not in retained_gaps:
            placement, position = restore_placement(
                root, subtree_height(subtree), await self.list_nodes()
            )
        # Unplaced fragments are leaves. Keep a subtree together at the end
        # of the top-level tree when its original slot cannot accept it.
        if placement is None and subtree.children:
            placement = Placement()
        if placement is not None and position is None:
            position = await self._position(placement)
        order = await self._next_unplaced_order() if placement is None else None
        now = utc_now()
        changes = {
            "deleted_at": None,
            "deletion": None,
            "updated_at": now,
            "revision": OutlineNode.revision + 1,
            "same_as_revision": None,
        }
        await self._including_deleted.update(
            root.id,
            parent_id=placement.parent_id if placement is not None else None,
            position=position,
            unplaced_order=order,
            **changes,
        )
        await self._including_deleted.update_many(
            (node.id for node in subtree.walk() if node.id != root.id), **changes
        )
        return subtree

    async def undo_remove_nodes(self, ids: list[UUID]) -> None:
        """Remove exactly the classified rows without cascading to any other node."""
        self._require_lock()
        now = utc_now()
        await self._nodes.update_many(
            ids, deleted_at=now, updated_at=now, deletion={"kind": "assist"}
        )

    async def undo_unplace(
        self, pieces: Iterable[tuple[UUID, int | None, int | None]]
    ) -> None:
        self._require_lock()
        now = utc_now()
        # Two CASE expressions plus the ID filter use up to five binds per row.
        for batch in batched(pieces, PLACEMENT_WRITE_BATCH):
            await self._nodes.update_many(
                (node_id for node_id, _, _ in batch),
                parent_id=None,
                position=None,
                unplaced_order=case(
                    {node_id: order for node_id, order, _ in batch},
                    value=OutlineNode.id,
                    else_=OutlineNode.unplaced_order,
                ),
                updated_at=now,
                revision=OutlineNode.revision + 1,
                same_as_revision=case(
                    {node_id: revision for node_id, _, revision in batch},
                    value=OutlineNode.id,
                    else_=OutlineNode.same_as_revision,
                ),
            )

    async def apply_arranged(
        self,
        live: list[OutlineNode],
        placements: dict[UUID, tuple[UUID | None, UUID | None]],
        gaps: list[NewOutlineNode],
        origin_item_id: UUID,
    ) -> list[OutlineBranch]:
        self._require_lock()
        positions, renumbered = plan_arranged_positions(live, placements)
        now = utc_now()
        await self._assign_orders(OutlineNode.position, renumbered, updated_at=now)
        by_id = {node.id: node for node in live}
        for batch in batched(
            (identifier for identifier in placements if identifier in by_id),
            PLACEMENT_WRITE_BATCH,
        ):
            await self._nodes.update_many(
                batch,
                parent_id=case(
                    {identifier: placements[identifier][0] for identifier in batch},
                    value=OutlineNode.id,
                    else_=OutlineNode.parent_id,
                ),
                position=case(
                    {identifier: positions[identifier] for identifier in batch},
                    value=OutlineNode.id,
                    else_=OutlineNode.position,
                ),
                unplaced_order=None,
                updated_at=now,
                revision=OutlineNode.revision + 1,
                same_as_revision=None,
            )
        for gap in gaps:
            gap.position = positions[gap.id]
        by_id.update(
            (node.id, node) for node in await self._insert_nodes(gaps, origin_item_id)
        )
        return [OutlineBranch(by_id[identifier]) for identifier in placements]

    async def restore_anchor(
        self, node_id: UUID, state: State, effective_revision_before: int
    ) -> None:
        node = await self._for_edit(node_id, None)
        await self._nodes.update(
            node_id,
            state=state,
            updated_at=utc_now(),
            revision=node.revision + 1,
            same_as_revision=effective_revision_before,
        )

    async def assign_unplaced_orders(self, displaced: dict[UUID, int]) -> None:
        """Number legacy rows or move only the rows that reused a saved slot."""
        self._require_lock()
        await self._assign_orders(OutlineNode.unplaced_order, displaced)

    async def _assign_orders(
        self,
        column: InstrumentedAttribute[int | None],
        orders: dict[UUID, int],
        **changes: object,
    ) -> None:
        for batch in batched(orders.items(), ORDER_WRITE_BATCH):
            by_id = dict(batch)
            await self._nodes.update_many(
                by_id,
                **{column.key: case(by_id, value=OutlineNode.id, else_=column)},
                **changes,
            )

    async def restore_gap(
        self, gap_id: UUID, placement: Placement | None, *, elsewhere: bool
    ) -> None:
        self._require_lock()
        gap = await self._including_deleted.get(gap_id)
        if gap.deleted_at is None:
            raise RuntimeError("Only an outline tombstone can be restored")
        if placement is None:
            position = None
            order = await self._next_unplaced_order()
        else:
            position = await self._position(placement)
            order = None
        await self._including_deleted.update(
            gap_id,
            deleted_at=None,
            deletion=None,
            parent_id=placement.parent_id if placement is not None else None,
            position=position,
            unplaced_order=order,
            updated_at=utc_now(),
            revision=gap.revision + int(elsewhere),
            same_as_revision=None if elsewhere else gap.same_as_revision,
        )

    async def create_bulk(self, data: OutlineBulk) -> list[OutlineBranch]:
        return await self.create_tree(data.nodes, data)

    async def create_tree(
        self,
        nodes: list[BulkNode],
        placement: Placement,
        *,
        origin_item_id: UUID | None = None,
        unplaced: bool = False,
    ) -> list[OutlineBranch]:
        self._require_lock()
        if unplaced:
            return await self._create_unplaced(nodes, origin_item_id)
        depth = await self._parent_depth(placement.parent_id)
        planned: list[NewOutlineNode] = []
        self._plan_group(
            planned,
            nodes,
            placement.parent_id,
            await self._positions(placement, len(nodes)),
            depth,
            "body.nodes",
        )
        created = await self._insert_nodes(planned, origin_item_id)
        roots, _ = outline_tree(created, allow_orphans=True)
        return roots

    async def _create_unplaced(
        self, nodes: list[BulkNode], origin_item_id: UUID | None
    ) -> list[OutlineBranch]:
        if not nodes:
            return []
        first = await self._next_unplaced_order(count=len(nodes))
        planned = []
        for index, data in enumerate(nodes):
            path = f"body.nodes.{index}"
            if data.children:
                raise invalid_field(f"{path}.children", "outline_has_children")
            planned.append(
                NewOutlineNode(
                    data, None, None, path, unplaced_order=first + index * POSITION_GAP
                )
            )
        return [
            OutlineBranch(node)
            for node in await self._insert_nodes(planned, origin_item_id)
        ]

    def _plan_group(
        self,
        planned: list[NewOutlineNode],
        nodes: list[BulkNode],
        parent_id: UUID | None,
        positions: Iterable[int],
        depth: int,
        path: str,
    ) -> None:
        if nodes and depth >= MAX_DEPTH:
            raise invalid_field(path, "outline_too_deep")
        for index, (data, position) in enumerate(zip(nodes, positions, strict=True)):
            node_path = f"{path}.{index}"
            node = NewOutlineNode(data, parent_id, position, node_path)
            planned.append(node)
            self._plan_group(
                planned,
                data.children,
                node.id,
                (index * POSITION_GAP for index in range(1, len(data.children) + 1)),
                depth + 1,
                f"{node_path}.children",
            )


def subtree_height(subtree: OutlineBranch) -> int:
    return 1 + max((subtree_height(child) for child in subtree.children), default=0)


@asynccontextmanager
async def outline_writer(
    factory: async_sessionmaker[AsyncSession], owner: UUID, project_id: UUID
) -> AsyncIterator[OutlineStore]:
    async with project_writer(factory, owner, project_id) as (session, project):
        yield OutlineStore(session, project, locked=True)
