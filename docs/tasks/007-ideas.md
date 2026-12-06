# Task 007 — Idea pool

> 中文摘要：灵感池。作者随手丢进来的碎片（人物、地点、事件、想要的剧情走向、史书里看到的冷门器物和习俗、某个意象），可以加标签、筛选、搜索、丢弃和找回。考据核实结果的字段先留好，但本任务不调用 AI，不填它。"安放到某场戏"要等场景表建好再加。不做界面。依据 `docs/design/story-layer.md` 第 3 节 `ideas` 和第 9 节第 1 步。

**Prerequisite:** Task 005 merged (shared project-child helper). Independent of Task 006; either may go first. **Read `AGENTS.md` and `docs/design/story-layer.md` §3 `ideas` first.**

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

### 2. Endpoints (under `/api/projects/{project_id}/ideas`)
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
