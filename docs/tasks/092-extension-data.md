# Task 092 — Extension data

> 中文摘要：为扩展加载独立的数据表和迁移，沿用核心的所有权隔离、启动检查与备份流程。删除项目时在同一事务中中断扩展任务；项目恢复后，其扩展记录重新可读。项目包继续使用第 3 版格式。

**Design:** E2 of [Extension points](../design/extension-points.md), sections 2, 7, 10, 11, 13 and 14.

**Review:** Coordinator review, then architect final review.

## Goal

Support operator-installed extensions that store project data while preserving access to the core with or without those extensions installed.

## Scope

- Validate table prefixes, extension foreign keys, protocol members and routes, including routes added during startup.
- Run core migrations first, then extension migrations with separate version tables. Share discovery across the server, CLI and launcher. Include pending extension migrations in startup checks, backups and restore.
- Accept isolation registry and route allow-list contributions through `inkstage.extension_tests`. Exercise the integration with a sample project-child table, route and run.
- Interrupt extension runs inside the project deletion transaction and cancel runner tasks after commit. Publish `stores_project_data` in extension discovery.
- Share the SQLite rebuild helper from migration 0023 and preserve extension rows and their foreign keys across core table rebuilds.

## Tests

- Check migration order, version isolation, repeat upgrades, refusal of pending migrations, launcher recovery and core Alembic checks with extension tables present.
- Exercise owned models, composite keys, route coverage and SQL guards with sample contributions. Check that missing registration and invalid prefixes, foreign keys, protocol members and routes fail.
- Exercise deletion, rollback, restoration, version 3 bundle round trips and core operation after removing the extension. Verify row and foreign-key integrity across a core table change.

## Acceptance

- The backend suite passes on SQLite and PostgreSQL.
- The launcher preserves its existing backup and upgrade behavior without an extension.

## Running it

- Run `uv run python -m app.cli migrate` from `server/` to upgrade the core and installed extensions without starting the server. The SQLite launcher backs up an existing database before any pending upgrade. Back up PostgreSQL with its own tools before running the CLI.
- An extension's `migrations()` returns the directory containing its `versions/` directory. The core runs those revision scripts through its Alembic environment and records their head in `alembic_version_x_{name}`.
- An `inkstage.extension_tests` entry point supplies an `IsolationContribution` from `tests.isolation.registry`. Register owned models with their scoped API routes and give a reason for each route exempted from the isolation suite.

## Out of scope

Services for extensions to write core tables, bundle format changes, frontend integration and production extensions.
