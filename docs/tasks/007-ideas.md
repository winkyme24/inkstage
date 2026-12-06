# Task 007 — Idea pool

> 中文摘要：灵感池。作者随手丢进来的碎片（人物、地点、事件、想要的剧情走向、史书里看到的冷门器物和习俗、某个意象），可以加标签、筛选、搜索、丢弃和找回。考据核实结果的字段先留好，但本任务不调用 AI，不填它。"安放到某场戏"要等场景表建好再加。不做界面。依据 `docs/design/story-layer.md` 第 3 节 `ideas` 和第 9 节第 1 步。

**Prerequisite:** Task 006 merged (project-child helper hardening, project-level writes). May run in parallel with the `usage_events` fix PR (`fix/usage-events-replace-guard`, migration `0007`): **whichever of the two merges second rebases onto `main` and points its migration's `down_revision` at the new head**; `alembic heads` must show one head. **Read `AGENTS.md` (rules 3, 5, 9), `docs/design/story-layer.md` §3 `ideas` and the Task 006 code (`app/services/entities.py`, `app/services/projects.py`) first.**

**Review:** adds an owned table → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

A place to drop fragments at any time, find them again, and later hand them to the period reviewer and the placement helper.

## Scope

### 1. `ideas` (owned, soft-deleted)

| Field | Notes |
| --- | --- |
| id, owner_id, project_id, created_at, updated_at, deleted_at | Per `AGENTS.md` rules 3 and 9; created through the project-child helper, with its keys: `UNIQUE (id, owner_id)` and the composite foreign key `(project_id, owner_id) → projects (id, owner_id)` (Task 005 §3) |
| text | 1–4 000 characters |
| tags | JSON list of strings, 0–20 items, each 1–50 characters, trimmed, unique case-insensitively |
| status | `loose` / `discarded`. Default `loose` |
| check | Nullable JSON. **Server-owned**: the period reviewer's verdict and sources, written by a later task. Not accepted from clients in this task; always `null` for now |

`placed_scene_id` and the `placed` status from the design are **not** added in this task: the `scenes` table does not exist yet. They arrive with the scenes task (design §9 step 2), which adds the column, the foreign key and the status value together.

### 2. Writes and patterns reused from Task 006

- **Keys:** the model's `__table_args__` start with `*project_child_constraints("ideas")`. The metadata test from Task 006 §0 fails otherwise.
- **Project-level writes:** every create, change and delete runs in one short write transaction that first takes the project row (`FOR UPDATE` on PostgreSQL, the immediate transaction on SQLite), exactly like entities. Do not copy `entity_writer`: move it to `app/services/projects.py` as one shared helper (e.g. `project_writer(factory, owner_id, project_id)`) and use it from both modules.
- **Locked stores only write** (architect, PR #16 review): since this task touches `app/services/entities.py` anyway, make `EntityStore` remember whether it was built with the project lock and refuse `create` / `replace` when it was not (`RuntimeError`, with a test). Give the idea service the same property.
- **Search and tags:** case-insensitive matching uses `str.casefold()` in Python, as entity search does, so SQLite and PostgreSQL behave the same. Tag uniqueness compares casefolded values; the stored tag keeps the author's spelling of the first occurrence.
- **Text:** reject `\x00` in `text` and tags the same way Task 006 does (Task 008 replaces this with a shared type later).
- **Validation errors:** same envelope as Task 006, never echoing input values.
- **Append-only:** this task adds no append-only table, so `AGENTS.md` rule 5 (every unique key passed to `append_only()`) does not apply. If you find yourself adding one, stop and ask.

### 3. Endpoints (under `/api/projects/{project_id}/ideas`)
- `GET` — paginated, newest first; filters: `status` (default `loose`; `all` for both), `tag` (repeatable, all must match), `q` (case-insensitive substring on text). Excludes soft-deleted.
- `POST` — `{text, tags?}`.
- `GET /{idea_id}`
- `PATCH /{idea_id}` — `text`, `tags`, `status` (`loose` ↔ `discarded`). Discarding is reversible; it is not deletion.
- `DELETE /{idea_id}` — soft delete (gone from all lists, answers 404).
- `GET /api/projects/{project_id}/ideas/tags` — distinct tags in use on non-deleted ideas with their counts, sorted by count then name. Implement portably (load tags of the project's ideas and count in Python is acceptable at this scale; note it in the PR).

## Tests required

- CRUD; tag normalisation (trim, case-insensitive uniqueness, limits); every validation error.
- Filters: status default, `all`, multiple tags, `q`; pagination order.
- Discard and restore; soft delete hides from lists and tag counts.
- `check` cannot be set through the API (field ignored or `validation_failed` — choose `validation_failed` with `extra="forbid"`).
- Isolation: `ideas` registered in the suite as a nested resource and its routes covered by the route-completeness check (Task 005 §4); another user's project or idea → 404; ideas of a deleted project → 404.
- Composite keys: a direct insert of an idea whose `owner_id` differs from its project's owner is rejected by the database on both engines.
- No user content in logs (as in Task 006).
- Locale keys for every new error in both languages.

## Acceptance criteria

- A user can add, tag, search, discard, restore and delete ideas in a project; another user sees none of it.
- Migration runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Period review of an idea and anything else that calls a model. Placing ideas into scenes. Linking ideas to entities. Frontend.
