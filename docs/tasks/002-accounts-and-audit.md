# Task 002 — Accounts, sessions, roles and audit log

> 中文摘要：账号与登录。包括用户表、可吊销的服务端会话、改密码、四层角色与权限核心（写死的硬规则 + 可配置的策略文件）、只增不删的审计日志，以及管理账号用的命令行。本任务不做管理后台的 HTTP 接口：第一版只有 Admin 一个人，账号管理全走命令行。

**Prerequisite:** Task 001 merged. **Read `AGENTS.md` first.**

## Goal

A person can be given an account from the CLI, log in, change their password and log out. The role hierarchy, the permission helper and the audit log exist and are fully tested, ready for the admin console that comes later.

## Scope

### 1. Tables (with Alembic migration)

| Table | Key fields |
| --- | --- |
| `users` | id, email (stored lower-cased, unique), password_hash, display_name, role (`admin`/`super_admin`/`operator`/`user`), status (`active`/`disabled`), locale, must_change_password (bool), created_by_id (nullable), created_at |
| `sessions` | id, user_id → users, token_hash (SHA-256 of the cookie token, unique), created_at, expires_at |
| `audit_log` | id, actor_id (nullable → users), actor_role (`admin`/`super_admin`/`operator`/`system`), action, target_type, target_id, details (JSON), created_at |

- **Exactly one admin:** a partial unique index on `users(role) WHERE role = 'admin'` (supported by both SQLite and PostgreSQL), plus a service-level check with a clear error.
- Users are never deleted. There is no delete code path.

### 2. Authentication
- Passwords hashed with argon2 (`argon2-cffi`); parameters from settings so tests can use the cheapest ones. Minimum length 10.
- **Server-side sessions.** Login creates a `sessions` row and sets a cookie holding a random 256-bit token: `httpOnly`, `SameSite=Lax`, `Secure` unless `INKSTAGE_COOKIE_SECURE=false` (for local http development), lifetime `INKSTAGE_SESSION_TTL_DAYS` (default 30).
- Every request loads the session and the user. A missing, expired or revoked session, or a disabled user, answers 401.
- Sessions are revoked (rows deleted) on: logout (that session), password change (all other sessions), password reset from the CLI (all), user disabled (all), role changed (all).
- One dependency, `get_current_user`, is the only way routes learn who is calling. Keep it small so that API-token authentication can be added beside the cookie later.
- Login failures: the same `auth.invalid_credentials` error for unknown email, wrong password and disabled account. After `INKSTAGE_LOGIN_MAX_FAILURES` (default 5) failures for an email within 15 minutes, further attempts for it are refused for 15 minutes. An in-memory counter behind a small interface is enough (single process).
- State-changing requests carrying an `Origin` header that is not in `INKSTAGE_ALLOWED_ORIGINS` are rejected.
- While `must_change_password` is true, every endpoint except `auth/me`, `auth/password` and `auth/logout` answers `auth.password_change_required`.

Endpoints:
- `POST /api/auth/login` `{email, password}`
- `POST /api/auth/logout`
- `GET /api/auth/me` → id, email, display_name, role, locale, must_change_password
- `POST /api/auth/password` `{current_password, new_password}` → clears `must_change_password`
- `PATCH /api/me` `{display_name?, locale?}`

Locale resolution from Task 001 now prefers the logged-in user's `locale`.

### 3. Roles and permissions (`app/core/permissions.py`)
**Hard rules, in code** (see `AGENTS.md` rule 4):
- `Role` is an ordered enum. `can_act_on(actor, target)` is true only when the target's tier is strictly below the actor's.
- `can_grant(actor, role)` is true only when `role` is strictly below the actor's.
- Nobody changes their own role or status.
- The admin's role and status never change; the admin is never deleted.

**Configurable policy, `server/config/policy.yaml`** (path from `INKSTAGE_POLICY_FILE`):

| Permission | super_admin | operator |
| --- | --- | --- |
| `manage_operators` | ✓ | |
| `manage_users` | ✓ | ✓ |
| `view_global_usage` | ✓ | ✓ |

- `admin` implicitly holds every permission and is not listed in the file. `user` holds none.
- There is deliberately no permission for reading other users' content (`AGENTS.md` rule 4).
- Loaded and validated at startup. The server refuses to start if the file names an unknown role or permission, grants anything to `user`, mentions `admin`, or gives `operator` a permission `super_admin` lacks.
- `require(permission)` is the FastAPI dependency routes will use. No route needs it yet; test it with a route registered only in the test suite.

### 4. Audit log (`app/core/audit.py`)
- `audit.record(session, actor, action, target_type, target_id, details)` adds an entry to the caller's transaction. It stores the actor's role at that moment. `actor=None` means the CLI and is stored as `system`.
- **Append-only, enforced twice:**
  - database triggers that raise on `UPDATE` and `DELETE` of `audit_log`, written for both SQLite and PostgreSQL in the migration
  - an ORM `before_flush` guard that raises if an `AuditLog` object is modified or deleted
- `audit.visible_to(viewer)` returns a query filter implementing rule 5: `admin` sees all (including `system`); `super_admin` sees `operator` entries; `operator` and `user` see nothing.
- `details` holds ids and changed field names only. Never passwords, keys or user content.
- Recorded in this task: `user.created`, `user.disabled`, `user.enabled`, `user.role_changed`, `user.password_reset`.

### 5. CLI (`python -m app.cli …`)
The CLI is run by whoever controls the server, so it acts with full authority, but it still obeys the hard rules. Every command below writes an audit entry as `system`.

- `create-admin --email` — fails if an admin exists.
- `create-user --email --role [--display-name]` — role may be `super_admin`, `operator` or `user`. Sets `must_change_password`.
- `set-role --email --role` — refuses the admin; cannot create a second admin.
- `disable-user --email` / `enable-user --email` — refuses the admin.
- `reset-password --email` — works for every account including the admin; sets `must_change_password` (not for the admin).
- `audit list [--limit N] [--before ID]` — prints entries, newest first.

Passwords are read from an interactive prompt or with `--password-stdin`. Never from a command-line argument.

## Tests required

- Auth: login success and failure; identical error for unknown email, wrong password, disabled user; `me` hides the hash; e-mail matching is case-insensitive.
- Sessions: logout, password change, CLI reset, disable and role change each invalidate the right sessions; an expired session is rejected; the token is not stored in clear.
- Throttle: lockout after the configured failures, released after the window.
- Origin check on state-changing requests.
- `must_change_password` gate.
- Admin uniqueness: a second admin is impossible through the CLI and through a direct insert (the index rejects it) on both databases.
- Hard rules: every pair of tiers for `can_act_on` and `can_grant`; self-change refused; admin immutable.
- Policy: the default file enforces the matrix for each role; each invalid file described above stops startup with a clear message.
- Audit: `UPDATE` and `DELETE` fail through the ORM **and** through raw SQL on both databases; `visible_to` for every viewer tier against entries of every actor role, including an actor who was later promoted (visibility follows the recorded role); each CLI command writes its entry.
- CLI: every command, including the refusals.

## Acceptance criteria

- From an empty database: `create-admin`, log in over HTTP, change password, log out.
- CI green on both databases.
- `server/README.md` documents the CLI.

## Out of scope

HTTP endpoints for managing users or reading the audit log (backlog: admin console). API tokens (backlog). Projects and credentials (Task 003).
