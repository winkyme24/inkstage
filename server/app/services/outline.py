from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import load_only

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
    POSITION_GAP as POSITION_GAP,
)
from app.services.outline_order import (
    plan_unplaced_append,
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

MAX_POSITION = 2**63 - 1


@dataclass
class OutlineBranch:
    node: OutlineNode
    children: list["OutlineBranch"] = field(default_factory=list)

    def walk(self) -> Iterator[OutlineNode]:
        yield self.node
        for child in self.children:
            yield from child.walk()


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

    async def arrange_placement(
        self, parent_id: UUID | None, after_id: UUID | None
    ) -> Placement:
        self._require_lock()
        if after_id is not None:
            return Placement(parent_id=parent_id, after_id=after_id)
        first = await self._nodes.list(
            limit=1,
            extra=(
                OutlineNode.parent_id == parent_id,
                OutlineNode.position.is_not(None),
            ),
            order_by=(OutlineNode.position.asc(), OutlineNode.id.asc()),
        )
        return Placement(parent_id=parent_id, before_id=first[0].id if first else None)

    async def _position(self, placement: Placement, moving: UUID | None = None) -> int:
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
        if index == len(siblings):
            if lower <= MAX_POSITION - POSITION_GAP:
                return lower + POSITION_GAP
        else:
            upper = siblings[index].position
            assert upper is not None
            if upper - lower > 1:
                return (lower + upper) // 2

        now = utc_now()
        for i, sibling in enumerate(siblings, start=1):
            position = i * POSITION_GAP
            if sibling.position != position:
                await self._nodes.update(sibling.id, position=position, updated_at=now)
        if index == len(siblings):
            return (index + 1) * POSITION_GAP
        return index * POSITION_GAP + POSITION_GAP // 2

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
        path: str = "body",
        origin_item_id: UUID | None = None,
        created_at: datetime | None = None,
        unplaced_order: int | None = None,
    ) -> OutlineNode:
        await self._validate_entities(data.entity_ids, path=path)
        timestamps = {"created_at": created_at} if created_at is not None else {}
        return await self._nodes.create(
            title=data.title,
            body=data.body,
            purpose=data.purpose,
            state=data.state,
            pinned=data.pinned,
            entity_ids=[str(value) for value in data.entity_ids],
            parent_id=parent_id,
            position=position,
            origin_item_id=origin_item_id,
            **timestamps,
            unplaced_order=unplaced_order,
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

    async def create_imported(
        self,
        data: NodeFields,
        parent_id: UUID | None,
        position: int | None,
        created_at: datetime | None,
        *,
        unplaced_order: int | None = None,
    ) -> OutlineNode:
        """Insert into a fresh outline with a validated graph and order."""
        self._require_lock()
        return await self._create_at(
            data,
            parent_id,
            position,
            created_at=created_at,
            unplaced_order=unplaced_order,
        )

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

    async def _subtree(self, node: OutlineNode) -> OutlineBranch:
        return outline_branches(await self.list_nodes())[node.id]

    async def move(
        self, node_id: UUID, data: OutlineMove, *, revision: int | None = None
    ) -> OutlineNode:
        node = await self._for_edit(node_id, revision)
        subtree = await self._subtree(node)
        position = None
        unplaced_order = None
        if data.unplace:
            if subtree.children:
                raise invalid_field("body.unplace", "outline_has_children")
            unplaced_order = await self._next_unplaced_order(moving=node_id)
        else:
            depth = await self._parent_depth(data.parent_id, node_id)
            height = subtree_height(subtree)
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
        live = await self.list_nodes()
        subtree = outline_branches(live)[node_id]
        deletion: dict[str, str | None] = {"kind": "assist_gap"}
        root_deletion = deletion
        if not for_adoption:
            deletion = {"batch": str(uuid4())}
            root_deletion = deletion | sibling_anchors(root, live)
        now = utc_now()
        for node in subtree.walk():
            await self._nodes.soft_delete(
                node.id,
                deleted_at=now,
                updated_at=now,
                deletion=root_deletion if node.id == node_id else deletion,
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
        for node in subtree.walk():
            location = (
                {
                    "parent_id": placement.parent_id if placement is not None else None,
                    "position": position,
                    "unplaced_order": order,
                }
                if node.id == root.id
                else {}
            )
            await self._including_deleted.update(
                node.id,
                deleted_at=None,
                deletion=None,
                updated_at=now,
                revision=node.revision + 1,
                same_as_revision=None,
                **location,
            )
        return subtree

    async def undo_remove_nodes(self, ids: list[UUID]) -> None:
        """Remove exactly the classified rows without cascading to any other node."""
        self._require_lock()
        now = utc_now()
        for node_id in ids:
            await self._nodes.soft_delete(
                node_id, deleted_at=now, updated_at=now, deletion={"kind": "assist"}
            )

    async def undo_unplace(
        self, node_id: UUID, order: int | None, effective_revision_before: int | None
    ) -> None:
        node = await self._for_edit(node_id, None)
        await self._nodes.update(
            node_id,
            parent_id=None,
            position=None,
            unplaced_order=order,
            updated_at=utc_now(),
            revision=node.revision + 1,
            same_as_revision=effective_revision_before,
        )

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
        for node_id, order in displaced.items():
            await self._nodes.update(node_id, unplaced_order=order)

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
        return await self._create_group(
            nodes, placement, depth, "body.nodes", origin_item_id
        )

    async def _create_unplaced(
        self, nodes: list[BulkNode], origin_item_id: UUID | None
    ) -> list[OutlineBranch]:
        if not nodes:
            return []
        first = await self._next_unplaced_order(count=len(nodes))
        created = []
        for index, data in enumerate(nodes):
            path = f"body.nodes.{index}"
            if data.children:
                raise invalid_field(f"{path}.children", "outline_has_children")
            node = await self._create_at(
                data,
                None,
                None,
                path=path,
                origin_item_id=origin_item_id,
                unplaced_order=first + index * POSITION_GAP,
            )
            created.append(OutlineBranch(node))
        return created

    async def _create_group(
        self,
        nodes: list[BulkNode],
        placement: Placement,
        depth: int,
        path: str,
        origin_item_id: UUID | None,
    ) -> list[OutlineBranch]:
        if nodes and depth >= MAX_DEPTH:
            raise invalid_field(path, "outline_too_deep")
        created: list[OutlineBranch] = []
        for index, data in enumerate(nodes):
            node_path = f"{path}.{index}"
            node = await self._create_at(
                data,
                placement.parent_id,
                await self._position(placement),
                path=node_path,
                origin_item_id=origin_item_id,
            )
            children = await self._create_group(
                data.children,
                Placement(parent_id=node.id),
                depth + 1,
                f"{node_path}.children",
                origin_item_id,
            )
            created.append(OutlineBranch(node, children))
            placement = Placement(parent_id=placement.parent_id, after_id=node.id)
        return created


def subtree_height(subtree: OutlineBranch) -> int:
    return 1 + max((subtree_height(child) for child in subtree.children), default=0)


@asynccontextmanager
async def outline_writer(
    factory: async_sessionmaker[AsyncSession], owner: UUID, project_id: UUID
) -> AsyncIterator[OutlineStore]:
    async with project_writer(factory, owner, project_id) as (session, project):
        yield OutlineStore(session, project, locked=True)
