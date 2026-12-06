# Task 001 — Backend foundation

> 中文摘要：搭建后端地基。包括项目结构、配置、数据库与迁移、登录、四层角色与权限、数据按用户隔离、只增不删的审计日志、API 密钥加密存储、管理员命令行、后端多语言，以及 CI。本任务不调用任何 AI 模型，也不做前端。

**Read `AGENTS.md` first.** Its rules apply to everything here.

## Goal

A runnable FastAPI backend that every later feature builds on: accounts with four tiers, a central permission policy, per-user data isolation, an append-only audit log, encrypted credential storage, and CI. No AI calls and no frontend in this task.

## Scope

### 1. Project setup
- `server/` with the layout in `AGENTS.md`. Python 3.12, dependencies managed with `uv` (`pyproject.toml` + `uv.lock`).
- ruff (lint + format) and mypy (strict for `app/`) configured in `pyproject.toml`.
- `.gitignore` additions: `data/`, `.env`, `.env.*` (but keep `.env.example`), `.venv/`, `node_modules/`.
- `.env.example` with every setting and a short comment for each.

### 2. Configuration (`app/core/config.py`)
Use pydantic-settings, prefix `INKSTAGE_`. At least:
- `DATABASE_URL` (default `sqlite:///./data/inkstage.db`)
- `MASTER_KEY` (required; used to encrypt credentials; generate with a documented command)
- `SECRET_KEY` (sessions/tokens)
- `DEFAULT_LOCALE` (`en`), `SUPPORTED_LOCALES` (`en`, `zh-CN`)
- `POLICY_FILE` (path to the permission policy, default `config/policy.yaml`)

### 3. Database and migrations
SQLAlchemy 2.x typed models + Alembic. Must work on SQLite and PostgreSQL. Tables:

| Table | Key fields |
| --- | --- |
| `users` | id (UUID), email (unique), password_hash, display_name, role (`admin`/`super_admin`/`operator`/`user`), status (`active`/`disabled`), locale, created_by_id, created_at |
| `projects` | id, owner_id → users, name, writing_language, created_at, updated_at (story fields come in later tasks) |
| `credentials` | id, owner_type (`user`/`platform`), owner_id (nullable for platform), provider, label, base_url (nullable), encrypted_key, key_last4, models (JSON list, nullable), monthly_cap_usd (Decimal, nullable), enabled, created_at |
| `audit_log` | id, actor_id, actor_role, action, target_type, target_id, details (JSON), created_at |

A partial-unique constraint or service-level guarantee that **exactly one** `admin` exists.

### 4. Authentication
- Passwords hashed with argon2 (`argon2-cffi`).
- Login with email + password; session via a signed, httpOnly, SameSite=Lax cookie. Logout clears it.
- `GET /api/auth/me` returns the current user (no password hash).
- Disabled users cannot log in.

### 5. Roles and permission policy
- `config/policy.yaml` holds the default permission matrix below. Load it at startup; the code checks permissions only through one helper, e.g. `require(permission)` as a FastAPI dependency.

| Permission | admin | super_admin | operator | user |
| --- | --- | --- | --- | --- |
| `manage_super_admins` | ✓ | | | |
| `manage_operators` | ✓ | ✓ | | |
| `manage_users` (create, disable, group) | ✓ | ✓ | ✓ | |
| `manage_platform_credentials` | ✓ | | | |
| `manage_pricing` | ✓ | | | |
| `adjust_credits` | ✓ | ✓ | ✓ (per-transaction cap from config) | |
| `view_global_usage` | ✓ | ✓ | ✓ | |
| `view_user_content` | ✓ | ✓ | | |
| `view_audit_operator` | ✓ | ✓ | | |
| `view_audit_super_admin` | ✓ | | | |
| `view_audit_admin` | ✓ | | | |

- Hierarchy rules (enforced in the helper, with tests):
  - A manager can only create or modify accounts **strictly below** their own tier.
  - Managers cannot change their own role or status. (`admin` is never changeable by anyone via the API.)
  - Granted roles can never be at or above the granter's tier.

### 6. Data isolation
- A shared scoping helper (for example `scoped(query, Model, current_user)` or a repository base class) that restricts every user-owned query to the owner.
- Users access only their own projects and credentials. Managers with `view_user_content` may read (not modify) another user's projects; every such read writes an audit entry `content.viewed`.

### 7. Audit log
- `audit.record(actor, action, target_type, target_id, details)` service. Append-only: no update/delete functions exist; add a test that the ORM model has no update path used anywhere and that the API exposes none.
- Record at least: user created / disabled / role changed, credential created / deleted (platform pool), content viewed by a manager, admin password reset (CLI).
- `GET /api/admin/audit` returns entries visible to the caller per the tier rules (`admin` sees all; `super_admin` sees `operator` entries; `operator` sees none). Paginated.

### 8. Credentials
- Encrypt with `cryptography` Fernet using `MASTER_KEY`. Store `key_last4` for display.
- User endpoints: `GET/POST/DELETE /api/me/credentials` (own keys only). Responses show `provider`, `label`, masked key (`…last4`), `enabled`, `monthly_cap_usd`. Never return the plaintext or ciphertext.
- Admin endpoints for the platform pool: `GET/POST/DELETE /api/admin/credentials` (requires `manage_platform_credentials`).
- Supported `provider` values for now: `anthropic`, `openai`, `openai_compatible` (requires `base_url`).

### 9. Admin and user management API
- `POST /api/admin/users` (create user/operator/super_admin per hierarchy), `PATCH /api/admin/users/{id}` (status, role, display name), `GET /api/admin/users` (paginated).
- `GET/POST/PATCH/DELETE /api/projects` — minimal project CRUD for the owner (name, writing_language).

### 10. CLI (`python -m app.cli …`)
- `create-admin --email --password` — fails if an admin already exists.
- `reset-admin-password --password` — the only way to reset the admin password; writes an audit entry.
- `generate-master-key` — prints a new Fernet key.

### 11. Backend i18n
- Error responses use message keys (e.g. `errors.permission_denied`) translated from `server/app/locales/en.json` and `zh-CN.json`, chosen by the user's `locale` or `Accept-Language`. Both files contain every key.

### 12. CI
- GitHub Actions workflow on push and PR: `uv sync`, `ruff check`, `ruff format --check`, `mypy app`, `pytest`, `alembic upgrade head` on a fresh SQLite database.

## Tests required (pytest, no network)

- Auth: login success/failure, disabled user rejected, `me` hides password hash.
- Admin uniqueness: second admin cannot be created (CLI and API).
- Hierarchy: every pair of tiers tested for create/modify permissions; self-modification rejected; admin cannot be disabled or demoted.
- Policy: each permission in the matrix enforced for each role.
- Isolation: user A cannot list/read/update/delete user B's projects or credentials (expect 404, not 403, to avoid leaking existence).
- Manager content view: allowed for `super_admin`, forbidden for `operator`, writes `content.viewed`.
- Audit visibility per tier; no update/delete path exists.
- Credentials: stored ciphertext differs from plaintext; API never returns plaintext; masking correct; decrypt round-trip in the service layer.
- i18n: same error returns English and Chinese messages depending on locale; locale files have identical key sets.

## Acceptance criteria

- `uv run alembic upgrade head` creates the schema on SQLite; tests pass; CI is green.
- `uv run uvicorn app.main:app` starts; `/docs` shows the API.
- A short `server/README.md` explains setup, the CLI commands and how to run tests.

## Out of scope

AI provider calls, model routing, metering and credits (Task 002); any frontend and Docker (Task 003); story-layer data (later tasks).
