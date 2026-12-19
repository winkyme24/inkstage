# AGENTS.md — Rules for AI coding agents (and humans)

Read this file before every task. It holds the rules that apply to all work in this repository. Task-specific instructions live in `docs/tasks/`; work that is deliberately postponed is listed in `docs/tasks/backlog.md`. Who does what (architect, coordinator, implementer) is in `docs/workflow.md`.

**If a task file and this file disagree, or something is ambiguous:** do not stop and do not guess silently. Follow this file, choose the stricter reading, and list the point under **Open questions** in the PR description.

## What Inkstage is

Inkstage (墨台) is a writing workshop for fiction. **This repository is its personal edition**: one author, on their own computer, with their own model API keys, taking a story from an idea to a finished book. Its core is a **story layer** (world, characters, outline, scenes); **output modules** turn the story into a novel and a screenplay. The human author always has the final say. What the personal edition has is listed in `docs/design/personal-edition.md` section 1; see `README.md` for the product overview.

The personal edition has **one owner**. It has no registration, roles, permissions or account management, and none are to be added here.

**Every feature one writer can use is built here** (owner, 2026-12-19), for use with the writer's own model keys: AI review, automatic checking against the ledger, the AI crew, learning style and preferences, translation, advanced screenplay work, storyboard and other media. Each is built from its own design and task; do not add one, or a stub for one, without a task.

An official **web edition** is built in a separate private repository as closed extensions on this same core. They hold only what one writer alone has no use for: accounts for several people, teams, administration and compliance, the service's own billing and operation, and licence checking for organisations. Those are **not built here**; do not add them or their stubs. The personal edition mentions the web edition on one page and nowhere else. Which side a piece of work belongs to, and the only ways an extension may attach, are in `docs/design/extension-points.md`. The core never imports an extension, and no core route, screen or tool checks a feature state, a plan or a balance.

## Workflow

- **One task, one PR.** Work only on what the task file asks. Do not add features, refactors or dependencies beyond its scope. If you see something worth doing, list it under "Follow-ups" in the PR description.
- **Branch naming:** `feat/<short-name>`, `fix/<short-name>`, `docs/<short-name>`.
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `refactor:`).
- **PR description:** what changed, how to run it, how it was tested, anything left undone, **Open questions**, **Follow-ups**.
- **CI must pass.** Lint, type checks and tests run on every PR, on SQLite and PostgreSQL.
- **Keep the README honest.** Never describe a feature as available until it is merged and working.

## Commands

All backend commands run from `server/`.

```
uv sync                                  # install dependencies
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run pytest                            # SQLite by default
INKSTAGE_TEST_DATABASE_URL=postgresql+asyncpg://… uv run pytest   # same suite on PostgreSQL
uv run alembic upgrade head
uv run alembic check                     # models and migrations must agree
uv run uvicorn app.main:app --reload
uv run python -m app.cli --help
```

Run lint, type check and tests before opening a PR.

## Tech stack (do not change without an approved task)

| Area | Choice |
| --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic v2, pydantic-settings |
| Concurrency | **Async end to end**: `async def` routes, SQLAlchemy 2.x async ORM (`aiosqlite`, `asyncpg`), async provider clients. No blocking I/O inside request handlers |
| Database | SQLite by default; everything must also run on PostgreSQL. No dialect-only SQL except where a task names it (triggers, partial indexes) and covers both |
| Migrations | Alembic, `render_as_batch=True`, explicit constraint naming convention |
| Long actions | A multi-call action runs as an in-process asyncio background task with its status stored in the database and progress sent over SSE. No external queue (Celery, Redis) until a task approves one. The server runs as a single process for now |
| Streaming | Model adapters expose both a one-shot and a streaming call. HTTP streaming uses SSE |
| Frontend | React + TypeScript + Vite, i18next for translations |
| Tests | pytest + pytest-asyncio (backend), Vitest (frontend) |
| Lint / format | ruff (lint + format), mypy (strict on `app/`), ESLint + Prettier |
| Packaging | `uv` for Python dependencies, `pnpm` for the frontend |
| Deploy | One launcher (`python -m app.launch`) for every packaging: a Windows package (embedded Python, no install) and Docker + docker compose |

Run one server process per database. Startup recovery in a second process can mark the first process's in-flight calls as unknown.

## Repository layout

```
server/                FastAPI backend (run all backend commands here)
  app/
    core/              config, errors, i18n, security, identity, audit, ownership scoping
    db/                engine, session, base classes, column types
      models/          ORM models
      migrations/      Alembic
    ai/                provider adapters, catalogue, router, metering   ← the ONLY place that calls AI providers
    api/               HTTP routes
    services/          business logic
    locales/           en.json, zh-CN.json (backend messages)
    cli.py
  config/              models.yaml, pricing.yaml, presets.yaml (read at startup)
  tests/
web/                   React frontend
  src/locales/         en/*.json, zh-CN/*.json
docker/                Dockerfiles, compose files
docs/                  design notes, task files, assets
data/                  runtime data (database, uploads). Git-ignored. Never commit.
```

`INKSTAGE_DATA_DIR` defaults to `../data` relative to `server/` and is resolved to an absolute path at startup. There is exactly one data directory.

## Non-negotiable rules

### 1. No secrets and no manuscripts where they do not belong
- Never commit API keys, passwords, tokens, `.env` files or real user data. Only `.env.example` with placeholder values.
- `data/` and `.env*` (except `.env.example`) must stay in `.gitignore`.
- User creative content (manuscripts, characters, scenes) never belongs in the repo, including tests and fixtures. Tests use short invented samples.
- **Never write prompt or response text, or any other user content, to logs, audit entries, usage records or error messages.** Log ids, sizes and error classes only.

### 2. All AI calls go through `app/ai/`
- Nothing outside `app/ai/` may import a provider SDK (`anthropic`, `openai`, …) or call a provider HTTP API. This is enforced by ruff's banned-import rule; do not add ignores outside `app/ai/providers/`.
- Every model call carries a **call context**: user, action id, and project and crew role if any. Calls without context fail.
- The action fixes its payer at creation, and the core alone routes and meters every call while giving the payer only text-free accounting data.
- Business code asks for a **capability and tier**, never a model ID:
  - *capability*: `text` (later `image`, `audio`, `video`, `3d`)
  - *tier*: `fast` or `strong`
  - optional *role* (for example `review.logic`) that the catalogue may map to a different model
- Model IDs, prices and role mappings live in `server/config/`, never in code.
- **Never send a possibly billed request twice on your own.** Fail over to another credential only when the provider certainly did not do the work: the connection was never established, or the provider answered with an error (an HTTP error status, or an explicit error event before any text). Once a request has been sent and the outcome is unknown — read timeout, dropped connection, a stream that ended early — or once any response has arrived, record the attempt and stop.
- **Never hold a database transaction or connection across a provider call.** Finish or release the request's session first; record the result in a new short transaction afterwards.

### 3. Data isolation is enforced centrally
- Every table holding user data has a non-null `owner_id` column (the `OwnedMixin`), including child tables under a project. Ownership is never derived by joining through a parent.
- Isolation stays whole in the personal edition, although it has one owner: the web edition runs this same core. Do not shortcut it because "there is only one user".
- Account infrastructure — `users`, `sessions`, `audit_log` — is not user data and has no `owner_id`. Any other table without `owner_id` must be added to the isolation suite's explicit allow-list, with a comment saying why.
- All access to owned tables goes through the shared repository base in `app/core/`. Routes never write their own ownership checks. The session guards reject, outside `unscoped(reason)`:
  - any top-level select, update or delete on an owned table that was not scoped;
  - SQL written as a string in any form: `text()`, `literal_column()`, `extract()`, statement prefixes, suffixes and hints, custom operators, unquoted names, and `table()` / `column()` built by hand. Every table in a statement must belong to a mapped model. Build statements from the mapped models only. `func.count()` and a bare `exists()` contain a literal `*`: write `func.count(Model.id)` and `select(Model.id).exists()`.
  - adding or deleting owned objects through the unit of work, and any change to `owner_id`.
- `unscoped(reason)` is for the CLI and for aggregate reports that expose no content. It is never used under `app/api/`. Raw connections are never used under `app/api/` or `app/services/`.
- **References between owned tables carry the owner.** Every owned table has `UNIQUE (id, owner_id)`. A foreign key from one owned table to another is composite — `(project_id, owner_id) → projects (id, owner_id)` — so a row can only point at a parent of the same owner.
- A reference stored inside a JSON field cannot have a foreign key. Validate it through the repository when it is written, and resolve it through the repository when it is read; a target that is missing, deleted or not the caller's reads as missing.
- No ORM `relationship()` from a non-owned model to an owned model.
- Another user's record answers **404**, never 403.
- Every new owned table must be registered in the isolation test suite, and every route that returns owned data must be exercised by it; the suite fails if a table or a route is missing.

### 4. One owner, and who the current user is
- The personal edition has exactly one owner. The core asks one question of the outside, **who is the current user of this request**, through the identity interface (`docs/design/personal-edition.md` section 3). Core code never asks what kind of identity is in use and never reads a role.
- **No code path lets one account read another's creative content**, on any edition. If a deployment ever needs compliance review, it will be a separate, off-by-default setting designed in its own task, disclosed in the terms of service and visible to the affected user.
- Opening the personal edition without sign-in is protected as `personal-edition.md` section 2 says: loopback only, the launcher's one-time token, the session key beside the cookie, host, origin and fetch-metadata checks, safe methods that change nothing, an optional start password, and a required one before listening on any other address. Do not weaken or bypass any of them, including in development conveniences.
- User accounts are never hard-deleted.
- `LocalOwner` is the default identity. The core has no roles, permission policy or multi-account management.

### 5. Audit log and append-only tables
- The audit log is **append-only**, enforced in the database by triggers on both SQLite and PostgreSQL and by an ORM guard.
- Every append-only table (audit, usage, revision histories) uses the one shared mechanism: triggers that reject update, delete and, on SQLite, insert-or-replace of an existing row, plus `TRUNCATE` on PostgreSQL, and the ORM guard. Do not write a second mechanism.
- On SQLite, `REPLACE` removes the row that conflicts on **any** unique constraint. Pass every unique key of an append-only table (other than `id`) to the helper; a test compares the triggers with the model metadata and fails if one is missing.
- In the personal edition the core writes an audit entry for the few actions that change who can reach the data: setting, changing or removing the start password, a password reset from the launcher, and enabling listening beyond loopback. An entry is written in the same transaction as the action it records, with actor, action, target, timestamp and details.
- Who may read the audit log on a deployment with several accounts is not a core rule; it belongs to the extension that brings the accounts.

### 6. Credentials (API keys)
- Keys are encrypted at rest with the master keys from the environment (`INKSTAGE_MASTER_KEYS`, first key is primary, older keys still decrypt). Plaintext keys never appear in the API, the logs or the database.
- The API shows keys only in masked form (`…a1b2`).
- Deleting a credential **revokes** it: the ciphertext is wiped and the row stays, because usage records point to it.
- A user-supplied `base_url` is validated when saved and again before every call: `https` only and no private, loopback or link-local address, unless the operator sets `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`.
- When the operator sets an outbound proxy (`INKSTAGE_OUTBOUND_PROXY`), provider hostnames are resolved by the proxy and are never looked up here. `https` only, and literal private, loopback or link-local addresses and known local names are still refused, also when private base URLs are allowed; what a hostname resolves to can then be limited only by the proxy's own rules. Never claim otherwise in docs or UI. A proxy failure never falls back to a direct connection, and the proxy's address never appears in the API, the logs or an error message.
- Whoever holds the master keys and the database can decrypt the keys. Never claim otherwise in docs or UI.

### 7. Metering and money
- Every model call attempt is recorded (provider, model, credential, status, latency), with one usage line per unit: `token_in`, `token_cache_write`, `token_cache_read`, `token_out`, later `image`, `second`.
- Usage numbers come from the provider's response. If the provider reports none, record usage and cost as **unknown** (null), never as zero and never estimated.
- Usage records are append-only.
- An unknown cost never becomes zero and never hides the known ones: wherever a total is shown, report the exact sum of the known costs together with the number of calls whose cost is unknown.
- A call under way is recorded before the request is sent and is counted apart: in neither the known sum nor the calls of unknown cost, and shown wherever a total is shown. It becomes known or unknown when it ends; an attempt still open when its action has ended, or when the server starts, is unknown. A cap is checked before each call against the settled costs, so calls under way can carry a period over its cap; they do not make the cap unreliable.
- Include every known cost line in that sum, even when the same call also has an unknown cost line.
- A spending cap is checked against the same sum the totals show: every known cost line counts, including the known lines of a call that also has an unknown line; while the period holds any unknown cost, that sum is a lower bound and the cap is reported as unreliable.
- **Money is stored as integers in nano-USD** (1 USD = 1 000 000 000) in `BIGINT` columns named `*_nusd`. Do not use floats, and do not use `NUMERIC` columns, which are not exact on SQLite.
- Prices are configured as decimal strings in **USD per 1 000 000 units**. Cost of a usage line = `quantity × price ÷ 1 000 000`, computed with `Decimal` and rounded half-up to a whole nano-USD, once, per line. The unit price used is stored on the line.
- The HTTP API sends and accepts money as decimal strings in USD (`"0.0123"`).

### 8. Errors and internationalisation
- Every error response has one shape: `{"error": {"code": "permission_denied", "message": "…", "params": {…}}}`. `code` is stable and is what clients match on; `message` is translated.
- Language: the logged-in user's `locale`, else `Accept-Language`, else the default. Any `zh*` tag maps to `zh-CN` until other Chinese locales exist.
- No user-facing string is hard-coded. Frontend strings live in `web/src/locales/<lang>/*.json`, backend messages in `server/app/locales/`. Every key exists in **both** `en` and `zh-CN`.
- Logs and CLI output are English and exempt from translation. One exception: what the launcher shows a local user (start, backup and password-reset messages) is written in English and Simplified Chinese, kept in the launcher's own message file, and follows the operating system's language. It never contains user content.
- The interface language is independent of a project's writing language.

### 9. Deletion
- Rows that append-only records point to (users, projects, credentials, actions) are soft-deleted or disabled, never removed.

### 10. Output modules
- Each output module declares its inputs, the capability it needs and the format it produces. Do not couple the story layer to any single output format.
- The core's output modules (novel, screenplay) are ordinary packages inside this repository. Code from outside it is loaded only as an extension the server operator installed, in the way `docs/design/extension-points.md` section 2 describes. There is no upload, marketplace or runtime install.

### 11. Configuration has one source of truth
- `models.yaml`, `pricing.yaml` and `presets.yaml` are read at startup and are read-only at runtime. Do not add database overrides or admin endpoints for them without a task that says so. `presets.yaml` holds suggestions only (provider, base URL, suggested model ids): it never holds a price and never changes routing.

## Testing rules

- **Tests never call real AI providers.** Use the fake adapter or mocked HTTP. No network access in tests.
- Each PR adds tests for the behaviour it introduces, including permission and isolation tests where relevant.
- The suite must pass on SQLite and PostgreSQL.
- Keep tests fast: the whole suite should run in well under a minute. Tests use the cheapest argon2 parameters.
- Times are timezone-aware UTC everywhere.

## Code style

- Type hints everywhere in Python; keep functions small and named for what they do.
- Prefer clear, boring code over clever code. Comment the *why*, not the *what*.
- Database changes always come with an Alembic migration.
