# Backend skeleton (Task 001)

This branch provides the empty backend for review. There are no business tables,
accounts, model calls, or frontend yet.

## Setup and run

Install Python 3.12 and uv. Run all commands below from `server/`:

```sh
uv sync --locked
# Optional: copy .env.example to .env and adjust the settings.
uv run alembic upgrade head
uv run alembic check
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for OpenAPI, or request
http://127.0.0.1:8000/api/health. Health executes a database query and returns
`{"status":"ok","database":"ok"}`; a database failure returns a localized 503.

`INKSTAGE_DATA_DIR` defaults to the repository's `data/`. Relative data
directories are resolved against `server/`, independently of the working
directory, and created at application or migration startup. Without a database
URL override, the SQLite file is `<DATA_DIR>/inkstage.db`.
`server/.env.example` documents all five settings. Supported locales are a JSON
array; only the supplied English and Simplified Chinese catalogues are accepted.

The application uses a single process. Each request database dependency owns one
transaction, committing on success or rolling back on failure. Routes use
`SessionDependency`, which finishes the transaction before sending the response
so commit failures also return the safe error envelope. SQLite connections
enable foreign keys and WAL. Use generic SQLAlchemy `JSON` for future JSON columns.
No application table is created by the empty baseline migration.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest
uv run alembic upgrade head
uv run alembic check
```

Tests use temporary SQLite files by default. For PostgreSQL, create a dedicated
empty test database and set its URL before running the same suite:

```sh
export INKSTAGE_TEST_DATABASE_URL='postgresql+asyncpg://test_user:CHANGE_ME@localhost/inkstage_test'
uv run pytest
INKSTAGE_DATABASE_URL="$INKSTAGE_TEST_DATABASE_URL" uv run alembic upgrade head
INKSTAGE_DATABASE_URL="$INKSTAGE_TEST_DATABASE_URL" uv run alembic check
```

In PowerShell, use `$env:INKSTAGE_TEST_DATABASE_URL='...'` and
`$env:INKSTAGE_DATABASE_URL=$env:INKSTAGE_TEST_DATABASE_URL`.
Use an isolated database: tests create and remove their own test-only tables.
Tests never call AI providers or external HTTP services.
The SQLite-only pragma test is skipped on PostgreSQL; all shared behavior runs
on both. CI runs lint, format, strict typing, tests, and migration checks in both
database jobs on every push and PR.

The `uv run python -m app.cli --help` command in AGENTS.md belongs to the later
account-management CLI task and is not implemented in this skeleton.
Policy/model/pricing configuration files and their consumers also belong to
later tasks; `config/` is reserved here.

## Errors and shared types

Errors use `{"error":{"code":"...","message":"...","params":{}}}`.
Validation errors have code `validation_failed` and put their list of
`{field,type}` records in `params.errors`, preserving the object-shaped
`params` contract. Validation values and exception text are never returned.
Unknown framework errors are translated without exposing their detail text.
Unhandled exceptions are consumed before the server can log their content.

`Accept-Language` supports quality weights; any Chinese tag maps to `zh-CN`.
Otherwise a supported match or the configured default is used. Missing message
keys fall back to English, then the code. Error parameters must contain safe
metadata only, never manuscript or other user content.

`RecordMixin` supplies UUID identifiers and aware UTC creation timestamps;
`UTCDateTime` rejects naive input and restores timezone information on SQLite.
`Nusd` aliases SQLAlchemy `BigInteger`. Money helpers accept `Decimal` USD,
round half-up once to integer nano-USD, and return exact decimal USD strings.
