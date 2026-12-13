# Task 054 — Fail closed on SQLAlchemy escape hatches

> 中文摘要：会话保护只接受从项目映射模型构造的 SQL。禁止手写 SQL 片段，并用静态检查和测试记录 SQLAlchemy 需要重新审查的接口。

**Prerequisite:** Task 041, including the architect's review of the session guard. Read `AGENTS.md`. **Adds no migration.**

**Review:** Coordinator review, then architect final review.

## Goal

Keep scoped sessions on mapped models and catch the remaining ways SQLAlchemy accepts SQL strings.

## Scope

1. Reject tables that are outside the application mapping, including lightweight tables built by hand.
2. Reject raw statement prefixes, suffixes and hints, custom operators, and names with quoting explicitly disabled. Preserve the existing `unscoped(reason)` boundary.
3. Configure Ruff to flag the SQLAlchemy constructors for hand-built tables, columns, raw SQL, and unquoted names in routes and services.
4. Record the reviewed SQLAlchemy escape hatches in tests and check the exposed API surface for additions that need review.
5. Update rule 3 of `AGENTS.md` with the architect's wording.

## Tests required

Exercise the guard on SQLite and PostgreSQL for the rejected constructs, the explicit bypass and normal queries on mapped models. Check that existing application behaviour and queries still pass.

## Acceptance criteria

CI passes on both databases. The schema needs no migration.

## Out of scope

Changes to the owner model, database migrations, and unrelated hardening items.
