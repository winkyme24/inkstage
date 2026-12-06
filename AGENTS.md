# AGENTS.md — Rules for AI coding agents (and humans)

Read this file before every task. It holds the rules that apply to all work in this repository. Task-specific instructions live in `docs/tasks/`. When a task file and this file disagree, ask in the PR instead of guessing.

## What Inkstage is

Inkstage (墨台) is an open-source, self-hostable **universal creator platform**. Its core is a **story layer** (world, characters, scenes, each character's knowledge, canon). Pluggable **output modules** turn the story into novels, screenplays, storyboards, images, comics, audio, video and translations. A crew of AI agents (actors, writer, reviewers) works on scenes; the human author always has the final say. See `README.md` for the product overview.

## Workflow

- **One task, one PR.** Work only on what the task file asks. Do not add features, refactors or dependencies beyond its scope. If you see something worth doing, list it under "Follow-ups" in the PR description.
- **Branch naming:** `feat/<short-name>`, `fix/<short-name>`, `docs/<short-name>`.
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `refactor:`).
- **PR description:** what changed, how to run it, how it was tested, anything left undone, follow-ups.
- **CI must pass.** Lint, type checks and tests run on every PR.
- **Keep the README honest.** Never describe a feature as available until it is merged and working.

## Tech stack (do not change without an approved task)

| Area | Choice |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.x (typed ORM), Alembic, Pydantic v2, pydantic-settings |
| Database | SQLite by default; everything must also run on PostgreSQL. No SQLite-only SQL |
| Frontend | React + TypeScript + Vite, i18next for translations |
| Tests | pytest (backend), Vitest (frontend) |
| Lint / format | ruff (lint + format), mypy (strict on `app/`), ESLint + Prettier |
| Packaging | `uv` for Python dependencies, `pnpm` for the frontend |
| Deploy | Docker + docker compose |

## Repository layout

```
server/            FastAPI backend
  app/
    core/          config, security, i18n, permissions, audit
    db/            models, session, migrations (alembic)
    models_layer/  model provider adapters, router, metering   ← the ONLY place that calls AI providers
    api/           HTTP routes
    services/      business logic
  tests/
web/               React frontend
  src/locales/     en/*.json, zh-CN/*.json
docker/            Dockerfiles, compose files
docs/              design notes, task files, assets
data/              runtime data (database, uploads). Git-ignored. Never commit.
```

## Non-negotiable rules

### 1. No secrets in the repository
- Never commit API keys, passwords, tokens, `.env` files or real user data. Only `.env.example` with placeholder values.
- `data/` and `.env*` (except `.env.example`) must stay in `.gitignore`.
- User creative content (manuscripts, characters, scenes) never belongs in the repo, including in tests and fixtures. Tests use short invented samples.

### 2. All AI calls go through the model layer
- Nothing outside `app/models_layer/` may import a provider SDK (`anthropic`, `openai`, …) or call a provider HTTP API.
- Every model call must carry a **call context**: user, project (if any), action id and action type. The model layer meters every call and records a usage event. Calls without context must fail.
- Business code asks for a **capability and tier** (for example `text`, `review`), never a hard-coded model ID. Model IDs, prices and routing live in configuration.

### 3. Data isolation is enforced centrally
- Every user-owned record (projects and everything under them, credentials, usage, ledger entries) has an owner.
- All reads and writes of user-owned data go through the shared scoping helpers in `app/core/`. Do not write ad-hoc ownership checks in routes.
- Every new resource needs a test proving that user A cannot read, list, update or delete user B's data.

### 4. Roles and permissions
- Four tiers, from top to bottom: `admin` (exactly one), `super_admin`, `operator`, `user`.
- Permissions come from a policy table in configuration, not from `if role == ...` checks scattered in code. Use the shared permission helper.
- A tier can only create accounts for, grant permissions to, and see the actions of **tiers below it**. Granted permissions can never exceed the granter's own.
- Managers cannot act on themselves (top up their own credits, raise their own role). `admin` is the only exception.
- The `admin` account can never be disabled, demoted or deleted through the API. Password reset for `admin` is CLI-only.

### 5. Audit log
- Every action taken in the admin console (and every view of another user's content) writes an audit entry: actor, action, target, timestamp, details.
- The audit log is **append-only**. There is no update or delete path, in the API or in services.
- Visibility follows the tiers: a tier sees entries by tiers below it; `admin` entries are visible only to `admin`. Audit entries are never shown to ordinary users.

### 6. Credentials (API keys)
- Keys are encrypted at rest with a master key from the environment (`INKSTAGE_MASTER_KEY`). Never log, return or store plaintext keys.
- The API returns keys only in masked form (for example `sk-…a1b2`).
- Credentials belong either to a **user** (bring-your-own-key, the default) or to the **platform pool** (managed by `admin`).

### 7. Metering and credits
- Every model call produces a usage event: user, project, action, provider, model, credential, unit (`token_in`, `token_out`, `image`, `second`, …), quantity, cost in USD, credits charged, and whether it was billed to the user's own key or the platform pool.
- Calls on a user's own key are metered (cost is shown to the user) but **do not deduct platform credits**. Calls on the platform pool deduct credits.
- Credit balance changes only through the append-only credit ledger. Never update a balance field directly without a ledger entry.
- Use `Decimal` for money. Never use floats for prices, costs or credits.

### 8. Internationalisation
- No user-facing string is hard-coded in code. Frontend strings live in `web/src/locales/<lang>/*.json`; backend error messages use message keys translated from locale files.
- Every new string is added to **both** `en` and `zh-CN`.
- The interface language (a user setting) is independent of a project's writing language.

### 9. Output modules are plugins
- Each output module declares its inputs, the model capability it needs and the format it produces. Do not couple the story layer to any single output format.

## Testing rules

- **Tests never call real AI providers.** Use the fake provider adapter. No network access in tests.
- Each PR adds tests for the behaviour it introduces, including permission and isolation tests where relevant.
- Keep tests fast; the whole suite should run in well under a minute.

## Code style

- Type hints everywhere in Python; keep functions small and named for what they do.
- Prefer clear, boring code over clever code. Comment the *why*, not the *what*.
- Database changes always come with an Alembic migration.
