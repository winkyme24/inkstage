from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.projects import Limit, Offset
from app.core.auth import CurrentUser
from app.db.models.entities import Entity
from app.db.models.outline import OutlineNode
from app.db.session import SessionDependency
from app.services.entity_data import EntityKind, RevisionNumber
from app.services.outline import (
    OutlineBranch,
    OutlineStore,
    outline_tree,
    outline_writer,
)
from app.services.outline_data import (
    OutlineBulk,
    OutlineCreate,
    OutlineMove,
    OutlinePatch,
    State,
)

router = APIRouter(prefix="/api/projects/{project_id}/outline/nodes")


class OutlinePatchRequest(OutlinePatch):
    revision: RevisionNumber


class OutlineMoveRequest(OutlineMove):
    revision: RevisionNumber


class ResolvedEntity(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    kind: EntityKind


class MissingEntity(BaseModel):
    id: UUID
    missing: Literal[True] = True


class NodeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    parent_id: UUID | None
    origin_item_id: UUID | None
    position: int | None
    title: str
    state: State
    pinned: bool
    revision: int
    created_at: datetime
    updated_at: datetime
    entities: list[ResolvedEntity | MissingEntity] = Field(default_factory=list)
    scene_ids: list[UUID] = Field(default_factory=list)


class NodeDetail(NodeSummary):
    body: str | None
    purpose: str | None


class TreeNodeSummary(NodeSummary):
    body: str | None = None
    purpose: str | None = None
    effective_revision: int | None = None


class TreeNode(TreeNodeSummary):
    children: list["TreeNode"]


class DeletedTreeNode(TreeNodeSummary):
    deleted_at: datetime
    children: list["DeletedTreeNode"]


class OutlineTree(BaseModel):
    tree: list[TreeNode]
    unplaced: list[TreeNode]


_TREE_FIELDS = tuple(
    name for name in NodeSummary.model_fields if name not in ("entities", "scene_ids")
)


def references(
    node: OutlineNode, entities: dict[str, Entity]
) -> list[ResolvedEntity | MissingEntity]:
    return [
        ResolvedEntity.model_validate(entity)
        if (entity := entities.get(value)) is not None
        else MissingEntity(id=UUID(value), missing=True)
        for value in node.entity_ids
    ]


async def detail(store: OutlineStore, node: OutlineNode) -> NodeDetail:
    output = NodeDetail.model_validate(node)
    output.entities = references(node, await store.resolve_entities([node]))
    output.scene_ids = (await store.resolve_scene_links([node])).get(node.id, [])
    return output


def tree_values(
    node: OutlineNode, entities: dict[str, Entity], *, bodies: bool
) -> dict[str, object]:
    values = {name: getattr(node, name) for name in _TREE_FIELDS}
    values["effective_revision"] = node.effective_revision
    if bodies:
        values.update(body=node.body, purpose=node.purpose)
    values["entities"] = references(node, entities)
    return values


def tree_node(
    branch: OutlineBranch,
    entities: dict[str, Entity],
    *,
    bodies: bool,
    scene_links: dict[UUID, list[UUID]] | None = None,
) -> TreeNode:
    return TreeNode.model_validate(
        {
            **tree_values(branch.node, entities, bodies=bodies),
            "scene_ids": (scene_links or {}).get(branch.node.id, []),
            "children": [
                tree_node(child, entities, bodies=bodies, scene_links=scene_links)
                for child in branch.children
            ],
        }
    )


def deleted_tree_node(
    branch: OutlineBranch, entities: dict[str, Entity], *, bodies: bool
) -> DeletedTreeNode:
    values = tree_values(branch.node, entities, bodies=bodies)
    return DeletedTreeNode.model_validate(
        {
            **values,
            "deleted_at": branch.node.deleted_at,
            "scene_ids": [],
            "children": [
                deleted_tree_node(child, entities, bodies=bodies)
                for child in branch.children
            ],
        }
    )


async def read_store(
    project_id: UUID, user: CurrentUser, session: SessionDependency
) -> OutlineStore:
    return await OutlineStore.for_project(session, user.id, project_id)


async def write_store(
    project_id: UUID, user: CurrentUser, request: Request, session: SessionDependency
) -> AsyncIterator[OutlineStore]:
    await session.commit()
    factory: async_sessionmaker[AsyncSession] = request.app.state.write_session_factory
    async with outline_writer(factory, user.id, project_id) as store:
        yield store


ReadStore = Annotated[OutlineStore, Depends(read_store)]
WriteStore = Annotated[OutlineStore, Depends(write_store, scope="function")]


@router.get("", response_model_exclude_unset=True)
async def list_nodes(
    store: ReadStore,
    bodies: bool = False,
    origin_item_id: UUID | None = None,
    deleted: Annotated[
        bool, Query(description="Return only restorable outline deletions.")
    ] = False,
    offset: Offset = 0,
    limit: Limit = 50,
) -> OutlineTree | list[DeletedTreeNode]:
    """Return the live outline or one page of deletion roots and their subtrees."""
    if deleted:
        roots = [
            branch
            for branch in await store.trash()
            if origin_item_id is None or branch.node.origin_item_id == origin_item_id
        ]
        page = roots[offset : offset + limit]
        entities = await store.resolve_entities(
            node for branch in page for node in branch.walk()
        )
        return [deleted_tree_node(branch, entities, bodies=bodies) for branch in page]
    nodes = await store.list_nodes(origin_item_id=origin_item_id)
    tree, unplaced = outline_tree(nodes, allow_orphans=origin_item_id is not None)
    entities = await store.resolve_entities(nodes)
    scene_links = await store.resolve_scene_links(nodes)
    return OutlineTree(
        tree=[
            tree_node(branch, entities, bodies=bodies, scene_links=scene_links)
            for branch in tree
        ],
        unplaced=[
            tree_node(branch, entities, bodies=bodies, scene_links=scene_links)
            for branch in unplaced
        ],
    )


@router.post("", status_code=201)
async def create_node(data: OutlineCreate, store: WriteStore) -> NodeDetail:
    return await detail(store, await store.create(data))


@router.post("/bulk", status_code=201, response_model_exclude_unset=True)
async def create_nodes(data: OutlineBulk, store: WriteStore) -> list[TreeNode]:
    branches = await store.create_bulk(data)
    entities = await store.resolve_entities(
        node for branch in branches for node in branch.walk()
    )
    return [tree_node(branch, entities, bodies=True) for branch in branches]


@router.get("/{node_id}")
async def get_node(node_id: UUID, store: ReadStore) -> NodeDetail:
    return await detail(store, await store.get(node_id))


@router.patch("/{node_id}")
async def update_node(
    node_id: UUID, data: OutlinePatchRequest, store: WriteStore
) -> NodeDetail:
    return await detail(
        store, await store.update(node_id, data, revision=data.revision)
    )


@router.delete("/{node_id}", status_code=204)
async def delete_node(
    node_id: UUID,
    revision: Annotated[int, Query(ge=1, le=2**31 - 1)],
    store: WriteStore,
) -> None:
    await store.delete(node_id, revision=revision)


@router.post("/{node_id}/move")
async def move_node(
    node_id: UUID, data: OutlineMoveRequest, store: WriteStore
) -> NodeDetail:
    return await detail(store, await store.move(node_id, data, revision=data.revision))


@router.post("/{node_id}/restore", response_model_exclude_unset=True)
async def restore_node(node_id: UUID, store: WriteStore) -> TreeNode:
    """Restore a deletion by its root and return the subtree in its new location."""
    branch = await store.restore(node_id)
    return tree_node(
        branch,
        await store.resolve_entities(branch.walk()),
        bodies=True,
        scene_links=await store.resolve_scene_links(branch.walk()),
    )
