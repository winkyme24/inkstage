# Task 006 — Entities: character cards and world entries

> 中文摘要：人物卡和世界观条目共用一张 `entities` 表（人物、地点、势力、器物、设定），每次修改都生成一条只增不删的历史版本 `entity_revisions`，可以查看和恢复旧版本。人物卡分"表面形象"和"真实身份"两部分。设定条目要标注来历（史实 / 合理推演 / 虚构 / 艺术处理）和出处。只做后端数据和接口，不调用 AI，不做界面。依据 `docs/design/story-layer.md` D6、第 3 节 `entities` 和第 9 节第 1 步。

**Prerequisite:** Task 005 merged (it adds the shared project-child helper). **Read `AGENTS.md` and `docs/design/story-layer.md` (D4, D6, §3 `entities`) first.**

**Review:** adds owned and append-only tables → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

Authors can build and edit their cast and their world, with every change kept as history. The `revision` counter is what later retcon analysis (design D4) relies on, so it must be exact.

## Scope

### 0. Harden the project-child helper first (architect, Task 005 review)

Do these before adding the first table, in their own commit:

- **A child table cannot forget the helper.** Add a metadata test: every mapped class that uses `ProjectChildMixin` has a foreign key whose column pairs are exactly `(project_id → projects.id, owner_id → projects.owner_id)`. Today a model that omits `project_child_constraints()` has no project foreign key at all and nothing fails. Prove the test fires with a test-only model that leaves the constraints out.
- **`project_id` is immutable on the flush path too.** The repository refuses a `project_id` change, but `row.project_id = other` followed by a flush would move a child between the owner's own projects. Extend the existing `before_flush` guard that protects `owner_id` to refuse a changed `project_id` on any `ProjectChildMixin` row, with a test on both engines.
- Read `projects.settings` only through `ProjectSettings.from_storage`, never the raw column.

### 1. `entities` (owned, soft-deleted)

| Field | Notes |
| --- | --- |
| id, owner_id, project_id, created_at, updated_at, deleted_at | Per `AGENTS.md` rules 3 and 9; created through the project-child helper from Task 005, with its keys: `UNIQUE (id, owner_id)` and the composite foreign key `(project_id, owner_id) → projects (id, owner_id)` (Task 005 §3) |
| kind | `character` / `place` / `faction` / `item` / `lore`. Cannot be changed after creation |
| name | 1–200 characters, required |
| aliases | JSON list of strings, 0–20 items, each 1–200 characters, unique within the list |
| summary | Optional, max 2 000 characters |
| data | JSON, validated per kind (section 3), carries `schema_version` |
| provenance | `lore` only, required for lore and must be null otherwise: `historical` / `extrapolated` / `invented` / `artistic_licence` |
| sources | `lore` only, JSON list of citations `{title, locator?, url?}`, 0–20 items; must be empty for other kinds |
| secret | bool, default false. Lore that is not common knowledge in the story world |
| revision | int, starts at 1, +1 on every successful change, never reused |

Indexes: `(project_id, kind)`, and `(project_id, name)` for lookups. Names are **not** unique (two characters may share a name).

### 2. `entity_revisions` (owned, append-only)

| Field | Notes |
| --- | --- |
| id, owner_id, project_id, created_at | `owner_id` copied from the entity. Keys per Task 005 §3 |
| entity_id | Composite foreign key `(entity_id, owner_id) → entities (id, owner_id)` |
| revision | The revision number this snapshot represents. Unique together with `entity_id` |
| snapshot | JSON: every user-editable field of the entity at that revision (kind, name, aliases, summary, data, provenance, sources, secret) |
| note | Optional, max 500 characters: the author's change note |

- A row is written in the **same transaction** as every create, update and restore, including revision 1 on create.
- Append-only through the **one shared mechanism** (`AGENTS.md` rule 5): triggers that reject `UPDATE`, `DELETE` and, on SQLite, insert-or-replace of an existing row; `TRUNCATE` on PostgreSQL; plus the ORM guard.
  - If Task 002's trigger SQL is still inline in migration `0002`, first extract it into a migration helper that takes a table name (e.g. `append_only(table)` / `drop_append_only(table)`), make `0002`'s behaviour unchanged, and use the helper here. Do not copy the SQL.
  - Database-level tests on `entity_revisions`: `UPDATE`, `DELETE`, `INSERT OR REPLACE` / `REPLACE` (SQLite), and `TRUNCATE` and `INSERT … ON CONFLICT DO UPDATE` (PostgreSQL) are all rejected and leave the row unchanged.
- Soft-deleting an entity does **not** create a revision and does not change `revision`.

### 3. Per-kind `data` models (Pydantic, `extra="forbid"`, `schema_version: 1`)

**A card describes the entity as the story begins, or timelessly; anything that changes during the story will be a fact** (design §9 step 3). Fields below follow that rule.

All text fields are optional strings with sensible maximum lengths (stated below); all models also accept `extra_fields`: a JSON object of string keys to string values (max 30 keys, values max 2 000 characters). `extra_fields` is where genre templates will add fields later without a migration (design D6).

- **character**
  - `persona`: `role`, `temperament`, `goals`, `appearance`, `voice`, `background` (each max 2 000)
  - `true_self` (optional object): `identity`, `motive`, `hides` (each max 2 000)
  - `relations`: list of `{entity_id, label}` (max 50): the author's **starting-point note** on relationships. **Provisional:** when facts exist it moves to `state` facts through the `schema_version` upgrade hook. No feature other than display may depend on it.
- **place**: `description`, `atmosphere` (max 2 000 each), `parent_place_id` (optional, same-project `place` entity, no cycles)
- **faction**: `description`, `livelihood` (how it earns its living), `practice` (why its people train, what they practise), `structure` (max 2 000 each)
- **item**: `description`, `significance` (max 2 000 each), `initial_holder_id` (optional, same-project `character` or `faction`: who holds it as the story begins)
- **lore**: `content` (max 8 000)

**References inside `data`** (`relations[].entity_id`, `parent_place_id`, `initial_holder_id`) live in JSON and cannot have foreign keys (`AGENTS.md` rule 3). They are **validated through the project-child repository on write** — the target must be a non-deleted entity of the same project and owner, of the allowed kind — and **resolved through the same repository on read**. A target that is missing, deleted or not the caller's reads as missing (`"missing": true` added in the response only; the stored data is not changed). Never resolve them with a bare query.

Visibility of `true_self`: in this task every endpoint is used by the owner, who sees everything. Do **not** build role-based filtering of `true_self` (actors, writer) here; that belongs to the workbench tasks. Do add a single service function `character_brief(entity, viewer)` with only one supported viewer today, `author`, so that later tasks have one place to extend. It **fails closed**: an unknown viewer raises, and nothing ever falls back to returning `true_self`.

Add the version-upgrade hook pattern from Task 005 for `data`.

### 4. Optimistic concurrency
- `PATCH` and `restore` both require the client's current revision as a **`revision` field in the request body** (integer). Missing → `validation_failed`.
- If it does not match the stored revision: 409 with code `revision_conflict` and params `{current_revision}`. Nothing is written.
- The revision increment and the revision row are in one transaction; concurrent updates cannot both succeed (test with two sessions on PostgreSQL; on SQLite, a test that the second write sees the conflict is enough).

### 5. Endpoints (all under `/api/projects/{project_id}/entities`)
- `GET` — paginated; filters `kind`, `q` (case-insensitive match on name and aliases; keep it simple and portable, no full-text index); excludes deleted.
- `POST` — create; returns the entity with `revision: 1`.
- `GET /{entity_id}`
- `PATCH /{entity_id}` — partial update of user-editable fields except `kind`; optional `note` stored on the revision row. A PATCH that changes nothing returns the entity unchanged and writes no revision.
- `DELETE /{entity_id}` — soft delete. Other entities' `relations`, `parent_place_id` and `initial_holder_id` pointing at it are left as they are (reported as missing on read).
- `GET /{entity_id}/revisions` — paginated, newest first: revision, note, created_at (no snapshot in the list).
- `GET /{entity_id}/revisions/{revision}` — one snapshot.
- `POST /{entity_id}/revisions/{revision}/restore` — creates a **new** revision whose content equals the old snapshot (history is never rewritten). Requires the current revision (section 4). Restoring references to entities that are now deleted is allowed; they read as missing.

## Tests required

- CRUD for every kind; `kind` immutable; lore-only fields refused on other kinds and required on lore.
- Each `data` model: valid example, every max-length and type error, unknown field rejected, `extra_fields` limits.
- References: `relations` / `parent_place_id` / `initial_holder_id` to an entity of another project, another user, the wrong kind or a deleted entity are refused on write; deleted after write reads as `missing`; `parent_place_id` cycles refused.
- Revisions: create writes revision 1; each real change +1 and one revision row with the right snapshot; no-op PATCH writes nothing; soft delete writes nothing; restore creates a new revision equal to the old snapshot; the append-only cases listed in section 2 (database-level, both engines).
- Concurrency: stale revision → 409 `revision_conflict` and nothing written.
- Isolation: `entities` and `entity_revisions` registered in the suite as nested resources and their routes covered by the route-completeness check; another user's project or entity → 404; entities of a deleted project → 404.
- Composite keys: a direct insert of an entity or revision whose `owner_id` differs from its project's or entity's owner is rejected by the database on both engines.
- `character_brief` with an unknown viewer raises.
- No user content in logs: a test that creating and updating an entity logs no field values (capture logs, assert the name and summary do not appear).
- Locale keys for every new error in both languages.

## Acceptance criteria

- A user can create characters, places, factions, items and lore entries, link them, edit them, see their history and restore an older version; another user sees none of it.
- Migrations run on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Facts, scenes, knowledge (later steps of design §9). Genre templates that fill `extra_fields`. Import from manuscripts and any AI assistance. Role-based views of `true_self`. Frontend.
