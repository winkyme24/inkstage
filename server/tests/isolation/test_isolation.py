from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from httpx import AsyncClient
from sqlalchemy import (
    UniqueConstraint,
    delete,
    func,
    literal_column,
    select,
    text,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import DeclarativeBase, Mapper, aliased

from app.core.identity.local import LocalOwner
from app.core.ownership import OwnedMixin, OwnedRepository, ProjectChildMixin, unscoped
from app.db.base import Base
from app.db.models import (
    Credential,
    Entity,
    EntityRevision,
    Idea,
    ManuscriptReceipt,
    ModelCallPending,
    OutlineNode,
    OutputLayout,
    Project,
    ProjectRule,
    ReviewFinding,
    ReviewRun,
    Scene,
    SceneAdaptation,
    SceneCast,
    SceneDraft,
    SceneNode,
    SceneVersion,
)
from app.db.session import make_session_factory
from app.services.projects import project_children, project_repository
from tests.isolation.registry import AccountFactory
from tests.test_identities import IsolationIdentity, login

from .registry import Resource, extension_contributions
from .test_assist import ASSIST_REGISTRY, ASSIST_ROUTES
from .test_usage_isolation import METERING_REGISTRY, METERING_ROUTES

PROJECT_BODY = {"name": "Sample project", "writing_language": "zh-Hans"}
RULE_BODY = {"text": "Accept sample exception", "applies_to": "setting"}
SETTINGS_PATH = "/api/projects/{project_id}/settings"
WRITING_PATH = "/api/projects/{project_id}/writing"


async def create_project(client: AsyncClient) -> UUID:
    response = await client.post("/api/projects", json=PROJECT_BODY)
    assert response.status_code == 201
    return UUID(response.json()["id"])


REGISTRY: dict[type[OwnedMixin], Resource] = {
    Project: Resource(
        "/api/projects",
        "/api/projects/{identifier}",
        PROJECT_BODY,
        {"name": "Updated project"},
        item_methods=("GET", "PATCH", "DELETE"),
        item_posts=(("/api/projects/{identifier}/restore", {}),),
    ),
    Credential: Resource(
        "/api/me/credentials",
        "/api/me/credentials/{identifier}",
        {"provider": "openai", "label": "Sample", "key": "invented-key-sample"},
        {"label": "Updated credential"},
    ),
    ProjectRule: Resource(
        "/api/projects/{project_id}/rules",
        "/api/projects/{project_id}/rules/{rule_id}",
        RULE_BODY,
        {"text": "Updated sample rule"},
        parent=create_project,
        item_posts=(("/api/projects/{project_id}/rules/{rule_id}/restore", {}),),
    ),
    Entity: Resource(
        "/api/projects/{project_id}/entities",
        "/api/projects/{project_id}/entities/{entity_id}",
        {"kind": "character", "name": "Sample character"},
        {"name": "Updated character", "revision": 1},
        item_methods=("GET", "PATCH", "DELETE"),
        parent=create_project,
        item_posts=(("/api/projects/{project_id}/entities/{entity_id}/restore", {}),),
    ),
    Idea: Resource(
        "/api/projects/{project_id}/ideas",
        "/api/projects/{project_id}/ideas/{idea_id}",
        {"text": "Sample idea", "tags": ["Sample tag"]},
        {"text": "Updated idea"},
        item_methods=("GET", "PATCH", "DELETE"),
        parent=create_project,
        extra_reads=("/api/projects/{project_id}/ideas/tags",),
        item_posts=(("/api/projects/{project_id}/ideas/{idea_id}/restore", {}),),
    ),
    OutlineNode: Resource(
        "/api/projects/{project_id}/outline/nodes",
        "/api/projects/{project_id}/outline/nodes/{node_id}",
        {"title": "Sample node"},
        {"title": "Updated node", "revision": 1},
        item_methods=("GET", "PATCH", "DELETE"),
        parent=create_project,
        collection_key="tree",
        collection_posts=(
            (
                "/api/projects/{project_id}/outline/nodes/bulk",
                {"nodes": [{"title": "Sample"}]},
            ),
        ),
        item_posts=(
            (
                "/api/projects/{project_id}/outline/nodes/{node_id}/move",
                {"parent_id": None, "revision": 1},
            ),
            ("/api/projects/{project_id}/outline/nodes/{node_id}/restore", {}),
        ),
        delete_params={"revision": 1},
    ),
}


@dataclass(frozen=True)
class HistoryResource:
    parent: Resource
    collection: str
    item: str
    restore: str

    @property
    def routes(self) -> set[tuple[str, str]]:
        return {("GET", self.collection), ("GET", self.item), ("POST", self.restore)}


HISTORY_REGISTRY: dict[type[OwnedMixin], HistoryResource] = {
    EntityRevision: HistoryResource(
        REGISTRY[Entity],
        "/api/projects/{project_id}/entities/{entity_id}/revisions",
        "/api/projects/{project_id}/entities/{entity_id}/revisions/{revision}",
        "/api/projects/{project_id}/entities/{entity_id}/revisions/{revision}/restore",
    ),
}

ROUTE_ALLOW_LIST = {
    ("GET", "/api/extensions"): "Installed extensions and their feature names only.",
    ("GET", "/api/payers"): "Available payer identifiers and units without owned rows.",
    ("GET", "/api/features"): "Feature states for the signed-in account only.",
    ("GET", "/api/health"): "Platform and database health only.",
    ("GET", "/api/meta"): "Public configuration only.",
    ("GET", "/api/current-user"): "Current user's identity and locale only.",
    ("PUT", "/api/current-user/locale"): "Updates the current user's locale.",
    ("POST", "/api/current-user/setup-complete"): "Completes the current user's setup.",
    ("GET", "/api/model-presets"): "Shared read-only provider suggestions.",
    ("POST", "/api/local/session"): "Launcher handoff.",
    ("POST", "/api/local/session/password"): "Start password verification.",
    ("DELETE", "/api/local/session"): "Ends the current session.",
    ("GET", "/api/local/settings"): "Start password and listener state.",
    ("PUT", "/api/local/settings/locale"): "Owner interface language.",
    ("PUT", "/api/local/password"): "Updates the start password.",
    ("POST", "/api/local/setup-complete"): "Records completion of first run.",
    ("GET", "/api/outputs"): "Returns only registered output modules and formats.",
    ("GET", "/openapi.json"): "Public API schema.",
    ("GET", "/docs"): "Public Swagger documentation.",
    ("GET", "/redoc"): "Public ReDoc documentation.",
}

SCENES_PATH = "/api/projects/{project_id}/scenes"
IMPORT_PATH = "/api/projects/{project_id}/manuscript-import"
MANUSCRIPT_ROUTES = {
    ("GET", IMPORT_PATH),
    ("POST", IMPORT_PATH + "/preview"),
    ("POST", IMPORT_PATH),
    ("DELETE", IMPORT_PATH + "/{import_id}"),
}
OUTPUTS_PATH = "/api/projects/{project_id}/outputs/{form}"
OUTPUT_ROUTES = {
    ("GET", OUTPUTS_PATH + "/layout"),
    ("PUT", OUTPUTS_PATH + "/layout"),
    ("GET", OUTPUTS_PATH + "/report"),
    ("GET", OUTPUTS_PATH + "/export"),
}
SCENE_ROUTES = {
    (method, SCENES_PATH + suffix)
    for method, suffix in (
        ("GET", ""),
        ("POST", ""),
        ("GET", "/assembly"),
        ("POST", "/{scene_id}/context-preview"),
        ("GET", "/{scene_id}"),
        ("PATCH", "/{scene_id}"),
        ("DELETE", "/{scene_id}"),
        ("POST", "/{scene_id}/move"),
        ("POST", "/{scene_id}/restore"),
        ("POST", "/{scene_id}/erase"),
        ("GET", "/{scene_id}/draft"),
        ("PUT", "/{scene_id}/draft"),
        ("POST", "/{scene_id}/draft/replace"),
        ("GET", "/{scene_id}/versions"),
        ("POST", "/{scene_id}/versions"),
        ("GET", "/{scene_id}/versions/{version_id}"),
        ("PATCH", "/{scene_id}/versions/{version_id}"),
        ("DELETE", "/{scene_id}/versions/{version_id}"),
        ("PUT", "/{scene_id}/chosen"),
        ("DELETE", "/{scene_id}/chosen"),
        ("GET", "/{scene_id}/adaptations/{form}"),
        ("PUT", "/{scene_id}/adaptations/{form}/chosen"),
        ("DELETE", "/{scene_id}/adaptations/{form}/chosen"),
        ("POST", "/{scene_id}/adaptations/{form}/checked"),
    )
}


def assert_route_coverage(app: FastAPI) -> None:
    actual: set[tuple[str, str]] = set()
    for route in iter_route_contexts(app.routes):
        path, methods = route.path, route.methods
        assert path is not None and methods, f"Unhandled route: {route}"
        actual.update((method, path) for method in methods)

    covered = (
        METERING_ROUTES
        | ASSIST_ROUTES
        | SCENE_ROUTES
        | REVIEW_ROUTES
        | MANUSCRIPT_ROUTES
        | OUTPUT_ROUTES
        | {
            ("GET", "/api/projects/{project_id}/export"),
            ("POST", "/api/projects/{project_id}/export/ticket"),
            ("POST", "/api/projects/import"),
        }
        | {("GET", SETTINGS_PATH), ("PUT", SETTINGS_PATH)}
        | {("GET", WRITING_PATH), ("PUT", WRITING_PATH)}
    )
    contributions = extension_contributions()
    for resource in (*REGISTRY.values(), *contributions.resources.values()):
        covered.update(resource.routes)
    for history in HISTORY_REGISTRY.values():
        covered.update(history.routes)
    exempt = set(ROUTE_ALLOW_LIST)
    if not isinstance(app.state.identity, LocalOwner):
        exempt = {
            (method, path)
            for method, path in exempt
            if not path.startswith("/api/local/")
        }
    if isinstance(app.state.identity, IsolationIdentity):
        exempt |= {("POST", "/api/local/test-session")}
    assert not exempt & contributions.route_allow_list.keys()
    exempt |= contributions.route_allow_list.keys()
    assert not covered & exempt, "Isolation-covered routes must not be exempt"
    uncovered = actual - covered - exempt
    assert not uncovered, f"Uncovered routes: {sorted(uncovered)}"
    stale = (covered | exempt) - actual
    assert not stale, f"Stale routes: {sorted(stale)}"


async def test_route_completeness(app: FastAPI, client: AsyncClient) -> None:
    assert_route_coverage(app)


async def test_route_completeness_detects_unregistered_route(
    app: FastAPI, client: AsyncClient
) -> None:
    router = APIRouter()

    @router.get("/hidden", include_in_schema=False)
    async def hidden() -> None:
        pass

    app.include_router(router, prefix="/test")
    with pytest.raises(AssertionError, match=r"Uncovered routes:.*GET.*?/test/hidden"):
        assert_route_coverage(app)


# These tables store account, authentication and platform audit infrastructure.
# They have no creative-content owner and are deliberately excluded from isolation.
INFRASTRUCTURE_TABLES = frozenset({"users", "sessions", "audit_log"})
REVIEW_MODELS = {ReviewRun, ReviewFinding}
PROJECT_REVIEWS = "/api/projects/{project_id}/reviews"
SCENE_REVIEWS = "/api/projects/{project_id}/scenes/{scene_id}/reviews"
RUN = PROJECT_REVIEWS + "/{run_id}"
REVIEW_ROUTES = {
    ("GET", PROJECT_REVIEWS),
    ("GET", SCENE_REVIEWS),
    ("POST", SCENE_REVIEWS),
    ("POST", SCENE_REVIEWS + "/preview"),
    ("GET", RUN),
    ("POST", RUN + "/stop"),
    ("DELETE", RUN),
    ("PATCH", RUN + "/findings/{finding_id}"),
    ("GET", RUN + "/export"),
    ("POST", RUN + "/export/ticket"),
}


SCENE_STORE_REGISTRY = {
    ManuscriptReceipt,
    Scene,
    SceneCast,
    SceneNode,
    SceneDraft,
    SceneVersion,
    OutputLayout,
    SceneAdaptation,
}


def test_isolation_registry_covers_all_owned_models() -> None:
    owned = {
        mapper.class_
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
    }
    assert (
        owned
        == set(REGISTRY)
        | set(extension_contributions().resources)
        | set(METERING_REGISTRY)
        | set(HISTORY_REGISTRY)
        | ASSIST_REGISTRY
        | SCENE_STORE_REGISTRY
        | REVIEW_MODELS
        | {
            ModelCallPending
        }  # Internal queue exercised by the metering isolation tests.
    )
    owned_tables = {model.__tablename__ for model in owned}
    infrastructure = (
        INFRASTRUCTURE_TABLES | extension_contributions().account_tables.keys()
    )
    assert not owned_tables & infrastructure
    assert set(Base.metadata.tables) == owned_tables | infrastructure
    for name in infrastructure:
        assert "owner_id" not in Base.metadata.tables[name].c, name


def test_infrastructure_models_have_no_relationship_to_owned_models() -> None:
    for mapper in Base.registry.mappers:
        if not issubclass(mapper.class_, OwnedMixin):
            for relationship in mapper.relationships:
                assert not issubclass(relationship.mapper.class_, OwnedMixin), (
                    f"{mapper.class_.__name__}.{relationship.key} targets owned data"
                )


def test_owned_foreign_keys_keep_references_within_owner() -> None:
    owned_tables = {
        table
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, OwnedMixin)
        for table in mapper.tables
    }
    for table in owned_tables:
        assert any(
            isinstance(constraint, UniqueConstraint)
            and tuple(constraint.columns.keys()) == ("id", "owner_id")
            for constraint in table.constraints
        ), f"{table.name} requires UNIQUE (id, owner_id)"
        for foreign_key in table.foreign_key_constraints:
            if foreign_key.referred_table in owned_tables:
                pairs = {
                    (element.parent.name, element.column.name)
                    for element in foreign_key.elements
                }
                assert len(pairs) > 1 and ("owner_id", "owner_id") in pairs, (
                    f"{table.name}: {foreign_key.name} requires a composite "
                    "foreign key pairing the two owner_id columns"
                )


@pytest.mark.parametrize(
    "resource", REGISTRY.values(), ids=[model.__tablename__ for model in REGISTRY]
)
@pytest.mark.parametrize("management", [False, True], ids=["ordinary", "management"])
async def test_cross_owner_isolation(
    resource: Resource,
    management: bool,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    await assert_cross_owner_isolation(resource, management, client, account_factory)


async def assert_cross_owner_isolation(
    resource: Resource,
    management: bool,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    async def items(path: str) -> list[dict[str, object]]:
        response = await client.get(path)
        assert response.status_code == 200
        payload = response.json()
        if resource.collection_key is not None:
            payload = payload[resource.collection_key]
        assert isinstance(payload, list)
        return payload

    owner = await account_factory()
    other = await account_factory(management=management)
    await login(client, owner.id)
    parent_id = await resource.parent(client) if resource.parent else None
    collection = resource.collection.format(project_id=parent_id)
    created = await client.post(collection, json=resource.create_body)
    assert created.status_code == resource.create_status, created.text
    identifier = created.json()["id"]
    assert (await items(collection))[0]["id"] == identifier

    client.cookies.clear()
    await login(client, other.id)
    own_parent_id = await resource.parent(client) if resource.parent else None
    own_collection = resource.collection.format(project_id=own_parent_id)
    assert await items(own_collection) == []
    for template in resource.extra_reads:
        own = await client.get(template.format(project_id=own_parent_id))
        foreign = await client.get(template.format(project_id=parent_id))
        assert own.status_code == 200 and own.json() == []
        assert foreign.status_code == 404
        assert foreign.json()["error"]["code"] == "not_found"
    if resource.parent:
        for method in ("GET", "POST"):
            kwargs = {"json": resource.create_body} if method == "POST" else {}
            denied = await client.request(method, collection, **kwargs)
            assert denied.status_code == 404
            assert denied.json()["error"]["code"] == "not_found"
    for template, body in resource.collection_posts:
        denied = await client.post(template.format(project_id=parent_id), json=body)
        assert denied.status_code == 404
        assert denied.json()["error"]["code"] == "not_found"

    for project_id in {parent_id, own_parent_id}:
        routes = [
            (method, resource.item, resource.changes if method == "PATCH" else None)
            for method in resource.item_methods
        ]
        routes.extend(("POST", path, body) for path, body in resource.item_posts)
        for method, template, body in routes:
            existing, missing = (
                template.format(
                    project_id=project_id,
                    identifier=item_id,
                    rule_id=item_id,
                    entity_id=item_id,
                    idea_id=item_id,
                    node_id=item_id,
                )
                for item_id in (identifier, str(uuid4()))
            )
            params = resource.delete_params if method == "DELETE" else None
            foreign = await client.request(method, existing, json=body, params=params)
            absent = await client.request(method, missing, json=body, params=params)
            assert foreign.status_code == absent.status_code == 404
            assert foreign.json() == absent.json()
            assert foreign.json()["error"]["code"] == "not_found"

    client.cookies.clear()
    await login(client, owner.id)
    assert (await items(collection))[0]["id"] == identifier
    for template in resource.extra_reads:
        response = await client.get(template.format(project_id=parent_id))
        assert response.status_code == 200 and response.json()


@pytest.mark.parametrize("management", [False, True], ids=["ordinary", "management"])
async def test_settings_isolation(
    management: bool, client: AsyncClient, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    other = await account_factory(management=management)
    await login(client, owner.id)
    path = SETTINGS_PATH.format(project_id=await create_project(client))
    assert (await client.put(path, json={"theme": "Invented theme"})).status_code == 200

    client.cookies.clear()
    await login(client, other.id)
    for method in ("GET", "PUT"):
        kwargs = {"json": {"theme": "Unauthorized edit"}} if method == "PUT" else {}
        response = await client.request(method, path, **kwargs)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    client.cookies.clear()
    await login(client, owner.id)
    assert (await client.get(path)).json()["theme"] == "Invented theme"


async def test_owner_guard(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    user = await account_factory()
    async with make_session_factory(engine).begin() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        created = await repo.create(name="Sample", writing_language="en")
        assert (await repo.get(created.id)).owner_id == user.id
        assert (await repo.list())[0].id == created.id
        for statement in (
            select(Project),
            select(aliased(Project)),
            select(func.count(Project.__table__.c.id)),
            select(select(Project.id).subquery()),
            update(Project).values(name="Blocked"),
            delete(Project),
        ):
            with pytest.raises(RuntimeError, match="requires an owner scope"):
                await session.execute(statement)
        with unscoped("test a content-free aggregate"):
            assert await session.scalar(select(func.count()).select_from(Project)) == 1
            assert await session.scalar(text("SELECT count(*) FROM projects")) == 1
            assert await session.scalar(select(literal_column("1"))) == 1
        for statement in (
            text("SELECT 1"),
            select(Project).where(text("1 = 1")),
            select(literal_column("1")),
            select(Project).where(Project.name == literal_column("'Sample'")),
        ):
            with pytest.raises(RuntimeError, match="Textual SQL requires unscoped"):
                await session.execute(statement)
        with pytest.raises(RuntimeError, match="Textual SQL requires unscoped"):
            await repo.list(extra=(Project.name == literal_column("'Sample'"),))
        with pytest.raises(RuntimeError, match="requires an owner scope"):
            await session.execute(select(Project))
        with pytest.raises(ValueError, match="requires a reason"), unscoped(" "):
            pytest.fail("Blank scope bypass reason was accepted")


async def assert_extension_guards(engine: AsyncEngine) -> None:
    async with make_session_factory(engine)() as session:
        for model in extension_contributions().resources:
            for statement in (select(model), update(model), delete(model)):
                with pytest.raises(RuntimeError, match="requires an owner scope"):
                    await session.execute(statement)


async def test_extension_owner_guards(engine: AsyncEngine) -> None:
    await assert_extension_guards(engine)


async def test_owned_flush_insert_is_rejected(
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    async with make_session_factory(engine)() as session:
        session.add(Project(owner_id=user.id, name="Sample", writing_language="en"))
        with pytest.raises(RuntimeError, match="inserts and deletes require unscoped"):
            await session.flush()


async def test_owned_flush_delete_is_rejected(
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    async with make_session_factory(engine)() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        row = await repo.create(name="Sample", writing_language="en")
        await session.delete(row)
        with pytest.raises(RuntimeError, match="inserts and deletes require unscoped"):
            await session.flush()


@pytest.mark.parametrize("allow_unscoped", [False, True])
async def test_owned_flush_cannot_change_owner(
    engine: AsyncEngine,
    account_factory: AccountFactory,
    allow_unscoped: bool,
) -> None:
    user, other = await account_factory(), await account_factory()
    async with make_session_factory(engine)() as session:
        repo = OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))
        row = await repo.create(name="Sample", writing_language="en")
        row.name = "Updated"
        await session.flush()
        row.owner_id = other.id
        with pytest.raises(RuntimeError, match="owner_id is immutable"):
            if allow_unscoped:
                with unscoped("verify that flush still enforces immutable ownership"):
                    await session.flush()
            else:
                await session.flush()


def assert_project_child_keys(mappers: Iterable[Mapper]) -> None:
    expected = {("project_id", "projects.id"), ("owner_id", "projects.owner_id")}
    for mapper in mappers:
        if not issubclass(mapper.class_, ProjectChildMixin):
            continue
        assert any(
            {(part.parent.name, part.target_fullname) for part in key.elements}
            == expected
            for key in mapper.local_table.foreign_key_constraints
        ), f"{mapper.class_.__name__} requires the composite project owner key"


def test_project_children_have_composite_project_key() -> None:
    assert_project_child_keys(Base.registry.mappers)


def test_project_child_key_check_detects_missing_constraint() -> None:
    class TestBase(DeclarativeBase):
        pass

    class MissingProjectKey(ProjectChildMixin, TestBase):
        __tablename__ = "missing_project_key"

    with pytest.raises(AssertionError, match="MissingProjectKey requires"):
        assert_project_child_keys(TestBase.registry.mappers)


async def test_project_child_cannot_move_projects_on_flush(
    engine: AsyncEngine, account_factory: AccountFactory
) -> None:
    owner = await account_factory()
    async with make_session_factory(engine)() as session:
        projects = project_repository(session, owner.id)
        first = await projects.create(name="First", writing_language="en")
        second = await projects.create(name="Second", writing_language="en")
        rules = await project_children(
            session, owner.id, first.id, ProjectRule, ProjectRule.deleted_at.is_(None)
        )
        rule = await rules.create(text="Sample")
        rule.project_id = second.id
        with pytest.raises(RuntimeError, match="project_id is immutable"):
            await session.flush()


@pytest.mark.parametrize("history", HISTORY_REGISTRY.values())
@pytest.mark.parametrize("management", [False, True], ids=["ordinary", "management"])
async def test_history_isolation(
    history: HistoryResource,
    management: bool,
    client: AsyncClient,
    account_factory: AccountFactory,
) -> None:
    owner = await account_factory()
    other = await account_factory(management=management)
    await login(client, owner.id)
    assert history.parent.parent is not None
    project_id = await history.parent.parent(client)
    created = await client.post(
        history.parent.collection.format(project_id=project_id),
        json=history.parent.create_body,
    )
    assert created.status_code == 201
    parameters = {"entity_id": created.json()["id"], "revision": 1}
    own_history = history.collection.format(project_id=project_id, **parameters)
    assert (await client.get(own_history)).json()[0]["revision"] == 1

    client.cookies.clear()
    await login(client, other.id)
    other_project = await history.parent.parent(client)
    for parent in (project_id, other_project):
        for method, template in history.routes:
            response = await client.request(
                method,
                template.format(project_id=parent, **parameters),
                json={"revision": 1} if method == "POST" else None,
            )
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"

    client.cookies.clear()
    await login(client, owner.id)
    assert (await client.delete(f"/api/projects/{project_id}")).status_code == 204
    collection = history.parent.collection.format(project_id=project_id)
    item = history.parent.item.format(project_id=project_id, **parameters)
    assert (await client.get(collection)).status_code == 404
    assert (
        await client.post(collection, json=history.parent.create_body)
    ).status_code == 404
    assert (await client.get(item)).status_code == 404
    assert (await client.get(own_history)).status_code == 404
