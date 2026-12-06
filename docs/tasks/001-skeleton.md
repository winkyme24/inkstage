# Task 001 — Backend skeleton

> 中文摘要：搭后端骨架。包括项目结构、配置、异步数据库与迁移、统一的错误格式与后端多语言、健康检查接口，以及同时跑 SQLite 和 PostgreSQL 的 CI。本任务不建业务表，不做登录，不调用 AI，不做前端。

**Read `AGENTS.md` first.** Its rules apply to everything here.

## Goal

A runnable, empty FastAPI backend with every cross-cutting decision in place, so that later tasks only add features.

## Scope

### 1. Project setup
- `server/` with the layout in `AGENTS.md`. Python 3.12, `uv` (`pyproject.toml` + `uv.lock`).
- ruff (lint + format) and mypy (strict for `app/`) configured in `pyproject.toml`.
- ruff banned-import rule (`flake8-tidy-imports`, `TID251`): `anthropic` and `openai` are banned everywhere, with a per-file ignore for `app/ai/providers/*` only.
- `.gitignore` additions: `data/`, `.env`, `.env.*` (keep `.env.example`), `.venv/`, `node_modules/`.
- `server/.env.example` with every setting and a one-line comment for each.

### 2. Configuration (`app/core/config.py`)
pydantic-settings, prefix `INKSTAGE_`:
- `DATA_DIR` (default `../data`, resolved to an absolute path at startup, created if missing)
- `DATABASE_URL` (default: `sqlite+aiosqlite:///<DATA_DIR>/inkstage.db`)
- `TEST_DATABASE_URL` (optional; used by the test suite instead of a temporary SQLite file)
- `DEFAULT_LOCALE` (`en`), `SUPPORTED_LOCALES` (`en`, `zh-CN`)

Later tasks add their own settings. Do not add settings nothing uses yet.

### 3. Database (`app/db/`)
- Async engine and session factory; a FastAPI dependency that yields one session per request and commits or rolls back once.
- Declarative base with a constraint naming convention (needed for Alembic batch mode).
- Shared pieces:
  - UUID primary key (`sqlalchemy.Uuid`)
  - `created_at`, timezone-aware UTC. Add a `UTCDateTime` column type that stores UTC and always returns aware datetimes, because SQLite drops the time zone
  - JSON columns use the generic `sqlalchemy.JSON` type
  - `Nusd` type alias for `BigInteger` money columns (see `AGENTS.md` rule 7) and helpers `usd_to_nusd(Decimal) -> int`, `nusd_to_usd_str(int) -> str`
- SQLite connections: `PRAGMA foreign_keys=ON` and `journal_mode=WAL` on connect.
- Alembic with an async `env.py`, `render_as_batch=True`. One empty baseline revision.

### 4. Errors and backend i18n (`app/core/errors.py`, `app/core/i18n.py`)
- `AppError(code, status, params)` and an exception handler producing the envelope from `AGENTS.md` rule 8.
- FastAPI/Pydantic validation errors (422) and unhandled exceptions (500) use the same envelope, with codes `validation_failed` (params: list of `{field, type}`) and `internal_error`. A 500 never includes exception text.
- Message lookup from `server/app/locales/en.json` and `zh-CN.json` with `{param}` substitution; a missing key falls back to `en`, then to the code itself.
- Locale resolution: `Accept-Language` for now (the user's saved locale is added in Task 002), any `zh*` → `zh-CN`, otherwise the default.

### 5. Health endpoint
- `GET /api/health` → `{"status": "ok", "database": "ok"}` after a trivial query; database failure returns 503 with the error envelope.

### 6. CI (`.github/workflows/ci.yml`)
On push and PR, for the backend:
- `uv sync`, `ruff check`, `ruff format --check`, `mypy app`
- `pytest` twice: on SQLite, and on a PostgreSQL service container via `INKSTAGE_TEST_DATABASE_URL`
- `alembic upgrade head` then `alembic check` on both databases

## Tests required

- Health endpoint: ok, and 503 when the database is unreachable.
- Error envelope: an `AppError`, a validation error and an unhandled exception all produce the documented shape.
- i18n: the same error returns English and Chinese messages for `Accept-Language: en` / `zh-CN` / `zh-TW` / `zh`; the two locale files have identical key sets.
- `UTCDateTime` round-trips an aware datetime on both databases.
- SQLite enforces foreign keys (use a throwaway test-only table).
- Money helpers: `usd_to_nusd` / `nusd_to_usd_str` round-trip exactly; half-up rounding at the nano-USD boundary.
- The banned-import rule works: a test file importing `openai` outside `app/ai/providers/` fails `ruff check` (assert via a subprocess on a temporary file).

## Acceptance criteria

- From `server/`: `uv run alembic upgrade head` works on a fresh SQLite file; `uv run uvicorn app.main:app` starts; `/docs` shows the API.
- CI is green on both databases.
- `server/README.md` explains setup, the commands in `AGENTS.md` and how to run the tests against PostgreSQL.

## Out of scope

Users, login, roles, audit (Task 002). Projects and credentials (Task 003). AI calls (Task 004). Frontend and Docker (backlog).
