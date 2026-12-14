import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Connection, MetaData, Table, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import instrumentation
from sqlalchemy.schema import DropTable

from app.cli import main
from app.core.config import Settings
from app.core.permissions import Role
from app.db.base import Base
from app.db.migrations.batch import batch_foreign_keys
from app.db.migrations.runner import MigrationError, current_revisions, migration_plan
from app.extensions.loader import ExtensionLoadError, discover_extensions
from app.launch_backup import prepare_database
from app.launch_messages import LaunchError
from app.main import create_app
from tests.accounts.conftest import AccountFactory
from tests.async_wait import wait_with_active_timeout
from tests.extension_data_sample import (
    COLLECTION,
    ITEM,
    DataSample,
    map_sample_run,
)
from tests.isolation import registry
from tests.isolation.registry import IsolationContribution, Resource
from tests.isolation.test_isolation import (
    assert_cross_owner_isolation,
    assert_extension_guards,
    assert_route_coverage,
    create_project,
)
from tests.isolation.test_isolation import (
    test_isolation_registry_covers_all_owned_models as assert_model_coverage,
)
from tests.isolation.test_isolation import (
    test_owned_foreign_keys_keep_references_within_owner as assert_owned_keys,
)
from tests.isolation.test_isolation import (
    test_project_children_have_composite_project_key as assert_project_keys,
)
from tests.test_extension_loader import TestEntryPoint, install
from tests.test_identities import download, login

PREFIX = "/api/x/sample"
VERSION_TABLE = "alembic_version_x_sample"
RESOURCE = Resource(
    PREFIX + COLLECTION,
    PREFIX + ITEM,
    {},
    {},
    item_methods=("GET",),
    parent=create_project,
    create_status=202,
)
ALLOW_LIST = {("POST", PREFIX + "/api/auth/me"): "Returns a fixed sample response."}


def unmap_sample(sample: DataSample) -> None:
    # SQLAlchemy only exposes whole-registry disposal. Keep the core mappers.
    run = sample.run
    Base.metadata.remove(run.__table__)
    manager = instrumentation.manager_of_class(run)
    Base.registry._dispose_manager_and_mapper(manager)
    Base.registry._managers.pop(manager)


@pytest.fixture
async def sample(
    engine: AsyncEngine,
    account_db: None,
    replace_extension_entry_points: pytest.MonkeyPatch,
) -> AsyncIterator[DataSample]:
    run = map_sample_run()
    extension = DataSample(run)
    table = run.__table__
    install(replace_extension_entry_points, extension)
    contribution = IsolationContribution({run: RESOURCE}, ALLOW_LIST)
    entries = (TestEntryPoint(lambda: contribution),)
    replace_extension_entry_points.setattr(
        registry, "entry_points", lambda **_: entries
    )
    try:
        yield extension
    finally:
        async with engine.begin() as connection:
            await connection.execute(DropTable(table, if_exists=True))
            await connection.execute(
                DropTable(Table(VERSION_TABLE, MetaData()), if_exists=True)
            )
        if table.key in Base.metadata.tables:
            unmap_sample(extension)


@pytest.fixture
async def migrated_sample(
    sample: DataSample, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> DataSample:
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
    assert await asyncio.to_thread(main, ["migrate"]) == 0
    return sample


async def test_migrations_and_restart(
    app: FastAPI,
    sample: DataSample,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(settings.data_dir))
    if settings.test_database_url:
        with pytest.raises(LaunchError, match="postgres_extension_migration"):
            await asyncio.to_thread(prepare_database, settings, None)
    with pytest.raises(MigrationError, match="Extension sample migrations are pending"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup must refuse a pending extension migration")
    plan = migration_plan(settings, discover_extensions())
    assert await asyncio.to_thread(main, ["migrate"]) == 0
    current = await current_revisions(settings, plan)
    assert current[VERSION_TABLE] == ("0001",)
    assert current["alembic_version"] == tuple(plan[0].heads)
    await asyncio.to_thread(command.check, plan[0].config)
    for _ in range(2):
        async with app.router.lifespan_context(app):
            assert app.state.extensions[0].name == "sample"
    assert await asyncio.to_thread(main, ["migrate"]) == 0
    assert await current_revisions(settings, plan) == current
    if settings.test_database_url:
        await asyncio.to_thread(prepare_database, settings, None)


@pytest.mark.parametrize("role", [Role.USER, Role.ADMIN])
async def test_sample_uses_generic_isolation_checks(
    migrated_sample: DataSample,
    settings: Settings,
    account_factory: AccountFactory,
    engine: AsyncEngine,
    replace_extension_entry_points: pytest.MonkeyPatch,
    role: Role,
) -> None:
    assert_model_coverage()
    assert_owned_keys()
    assert_project_keys()
    await assert_extension_guards(engine)
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        assert_route_coverage(app)
        await assert_cross_owner_isolation(RESOURCE, role, client, account_factory)
        without_resource = IsolationContribution({}, ALLOW_LIST)
        replace_extension_entry_points.setattr(
            registry,
            "entry_points",
            lambda **_: (TestEntryPoint(lambda: without_resource),),
        )
        with pytest.raises(AssertionError, match="Uncovered routes"):
            assert_route_coverage(app)
        with pytest.raises(AssertionError):
            assert_model_coverage()


@pytest.mark.parametrize("action", ["ondelete", "onupdate"])
async def test_core_foreign_key_actions_refused(
    sample: DataSample, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    foreign_key = next(
        key
        for key in sample.run.__table__.foreign_key_constraints
        if key.referred_table.name == "projects"
    )
    monkeypatch.setattr(foreign_key, action, "CASCADE")
    with pytest.raises(ExtensionLoadError, match="must omit ON DELETE and ON UPDATE"):
        discover_extensions()


@pytest.mark.parametrize("fail", [False, True])
async def test_interrupt_in_deletion_transaction(
    migrated_sample: DataSample,
    settings: Settings,
    account_factory: AccountFactory,
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
) -> None:
    interrupt = migrated_sample.interrupt_project

    async def fail_after_update(
        session: AsyncSession, owner: UUID, project_id: UUID
    ) -> None:
        assert await interrupt(session, owner, project_id)
        assert not migrated_sample.stopped.is_set()
        raise RuntimeError("Invented failure")

    if fail:
        monkeypatch.setattr(migrated_sample, "interrupt_project", fail_after_update)
    owner = await account_factory()
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        await login(client, owner.email)
        extensions = [
            entry
            for entry in (await client.get("/api/extensions")).json()
            if entry["name"] != "test_identity"
        ]
        assert extensions == [
            {
                "name": "sample",
                "features": ["sample.sample"],
                "stores_project_data": True,
            }
        ]
        project = await create_project(client)
        collection = RESOURCE.collection.format(project_id=project)
        run = (await client.post(collection)).json()["id"]
        await wait_with_active_timeout(migrated_sample.started.wait(), 2)
        item = RESOURCE.item.format(project_id=project, identifier=run)
        response = await client.delete(f"/api/projects/{project}")
        if fail:
            assert response.status_code == 500
            assert not migrated_sample.stopped.is_set()
            assert (await client.get(item)).json()["status"] == "running"
        else:
            assert response.status_code == 204
            await wait_with_active_timeout(migrated_sample.stopped.wait(), 2)
            assert (await client.get(item)).status_code == 404
            assert (
                await client.post(f"/api/projects/{project}/restore")
            ).status_code == 200
            assert (await client.get(item)).json()["status"] == "interrupted"


async def test_bundle_and_removing_extension(
    migrated_sample: DataSample,
    settings: Settings,
    account_factory: AccountFactory,
    replace_extension_entry_points: pytest.MonkeyPatch,
    engine: AsyncEngine,
) -> None:
    owner = await account_factory()
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        await login(client, owner.email)
        project = await create_project(client)
        collection = RESOURCE.collection.format(project_id=project)
        run = (await client.post(collection)).json()["id"]
        export_path = f"/api/projects/{project}/export?format=bundle"
        exported = await download(client, export_path)
        assert exported.status_code == 200
        assert exported.json()["format_version"] == 3
        assert run not in exported.text
        imported = await client.post("/api/projects/import", json=exported.json())
        assert imported.status_code == 201, imported.text
        copy = imported.json()["project_id"]
        assert (
            await client.get(RESOURCE.collection.format(project_id=copy))
        ).json() == []

    table = migrated_sample.run.__table__
    unmap_sample(migrated_sample)
    install(replace_extension_entry_points)
    await asyncio.to_thread(command.check, migration_plan(settings, ())[0].config)
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        await login(client, owner.email)
        standalone_bundle = (await download(client, export_path)).json()
        original_bundle = exported.json()
        assert standalone_bundle.pop("exported_at")
        assert original_bundle.pop("exported_at")
        assert standalone_bundle == original_bundle
        assert (await client.delete(f"/api/projects/{project}")).status_code == 204
    async with engine.connect() as connection:
        assert await connection.run_sync(
            lambda conn: inspect(conn).has_table(VERSION_TABLE)
        )
        assert (await connection.execute(table.select())).one().id == UUID(run)


def test_batch_foreign_keys_rejects_a_broken_child() -> None:
    engine = create_engine("sqlite://")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql(
                "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
            )
            connection.exec_driver_sql("INSERT INTO parent VALUES (1)")
            connection.exec_driver_sql("INSERT INTO child VALUES (1)")
            connection.commit()
            with (
                pytest.raises(
                    RuntimeError, match="Invalid foreign key after rebuilding"
                ),
                connection.begin(),
                Operations.context(MigrationContext.configure(connection)),
                batch_foreign_keys(),
            ):
                connection.exec_driver_sql("DELETE FROM parent WHERE id = 1")
            assert connection.exec_driver_sql("SELECT id FROM parent").scalar() == 1
    finally:
        engine.dispose()


async def test_core_batch_rebuild_preserves_extension_rows(
    migrated_sample: DataSample,
    settings: Settings,
    engine: AsyncEngine,
    account_factory: AccountFactory,
) -> None:
    owner, other = await account_factory(), await account_factory()
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client,
    ):
        await login(client, owner.email)
        project = await create_project(client)
        rows = RESOURCE.collection.format(project_id=project)
        assert (await client.post(rows)).status_code == 202
        assert (await client.post(rows)).status_code == 202

    def rebuild(connection: Connection) -> None:
        context = MigrationContext.configure(connection)
        with Operations.context(context) as operations, batch_foreign_keys():
            if connection.dialect.name == "sqlite":
                with operations.batch_alter_table("projects", recreate="always"):
                    pass
            else:
                with operations.batch_alter_table("projects") as batch:
                    batch.create_check_constraint("sample_rebuild", "name IS NOT NULL")
                operations.drop_constraint("sample_rebuild", "projects", type_="check")

    table = migrated_sample.run.__table__
    async with engine.connect() as connection:
        before = (await connection.execute(table.select().order_by(table.c.id))).all()
    assert len(before) == 2
    async with engine.begin() as connection:
        await connection.run_sync(rebuild)
    async with engine.connect() as connection:
        assert (
            await connection.execute(table.select().order_by(table.c.id))
        ).all() == before
        if connection.dialect.name == "sqlite":
            assert not (
                await connection.exec_driver_sql("PRAGMA foreign_key_check")
            ).all()
        with pytest.raises(IntegrityError):
            await connection.execute(
                table.insert().values(
                    id=uuid4(),
                    owner_id=other.id,
                    project_id=project,
                    created_at=before[0].created_at,
                    status="running",
                )
            )
