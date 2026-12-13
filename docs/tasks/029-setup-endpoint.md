# Task 029 — First-run setup endpoint

> 中文摘要：首次启动时，如果数据库里没有任何账号，且启动器为本次启动提供了令牌，网页可以创建唯一的管理员账号并直接登录。创建账号复用命令行服务，并在同一事务中写入审计记录。数据库只要已有任意账号（含停用账号），接口即返回 404。

**Prerequisite:** Task 023 (B3). Read section 7 (G3), sections 8 and 9.1, and section 13 (B4) of `docs/design/frontend.md`.

**Review:** Coordinator review, then architect final review (accounts).

## Scope

1. Add `POST /api/setup` with `token`, `email`, `password`, `display_name` and `locale`. Apply the same origin rules as other writes. Return 404 if any account exists or the launcher supplied no token for this start.
2. Compare the setup token in constant time before hashing a password. Give a token from an earlier start a dedicated error code. Keep the token out of settings representations, logs, audit entries and errors.
3. Use the CLI password rules and the `create-admin` account service. Create the admin, write the audit entry and start a session in one transaction. Concurrent requests create only one account. After success, `GET /api/meta` reports setup complete.
4. Document the launcher-provided setting in the environment example and server README. Register the route in the completeness suite and regenerate the web API files.

## Tests required

- Cover account creation, audit, session cookie, metadata, same-origin protection and CLI password rules on SQLite and PostgreSQL.
- Cover concurrent requests, a missing configured token, wrong, missing, empty and previous-start request tokens, and databases with only a user or a disabled account.
- Verify that logs, audit entries and error responses contain neither the token nor password.

## Acceptance criteria

Commit this task file first. Run Ruff lint and format checks, mypy, both database test suites and the web checks. CI passes after the PR is opened.

## Out of scope

The launcher and its lock file (B7), setup screens (F3) and backlog edits.
