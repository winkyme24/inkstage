# Task 005 — Project settings and project rules

> 中文摘要：给项目加上"项目设置"（想表达什么、题材、目标形态、两个严谨度旋钮）和"项目规则"（作者定下的全书豁免，比如"轻功高度不追究"）。只做后端数据和接口，不调用 AI，不做界面。依据 `docs/design/story-layer.md` 第 3 节"Project settings"和第 9 节第 1 步。

**Prerequisite:** Task 003 merged (ownership scoping and the isolation suite). **Read `AGENTS.md` and `docs/design/story-layer.md` §3 and §9 first.**

**Review:** adds an owned table → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

A project carries the author's intent and the rules the reviewers must respect, so later features (single-question help, review, the workbench) can read them.

## Scope

### 1. `projects.settings` (JSON, validated)
Add a non-null `settings` JSON column to `projects` (default: the empty settings object), validated by a Pydantic model `ProjectSettings` with a `schema_version` field (start at `1`).

| Field | Type | Notes |
| --- | --- | --- |
| `schema_version` | int | `1` |
| `theme` | string, optional | What the author wants to express, in their own words. Max 4 000 characters |
| `genres` | list of genre codes, 0–5 items, unique | Codes below. `other` may appear with `genre_other` |
| `genre_other` | string, optional | Free text, required if and only if `genres` contains `other`. Max 100 characters |
| `target_forms` | list of form codes, 0–6 items, unique | `web_serial`, `novel`, `short_drama`, `film`, `series`, `animation` |
| `rigour.logic` | `high` / `medium` / `low` | Default `medium` |
| `rigour.setting` | `high` / `medium` / `low` | Default `medium`. Covers both invented-world consistency and historical accuracy |

Genre codes (stable identifiers; their display names go in the frontend locale files later, not in the backend):

`wuxia`, `xianxia`, `xuanhuan`, `fantasy`, `scifi`, `apocalypse`, `infinite_flow`, `system`, `suspense`, `mystery`, `thriller`, `horror`, `supernatural`, `crime`, `history`, `alt_history`, `intrigue`, `palace`, `military`, `espionage`, `urban`, `workplace`, `business`, `family`, `youth`, `literary`, `biography`, `romance`, `sweet_romance`, `angst`, `lgbtq`, `comedy`, `time_travel`, `rebirth`, `esports`, `sports`, `light_novel`, `children`, `other`

Keep the code lists in one module (`app/services/project_settings.py` or similar) as `Literal`/`Enum` types. They are part of the API contract, not configuration.

- Unknown fields are rejected (`extra="forbid"`).
- Reading an older `schema_version` must upgrade it in memory; there is only version 1 today, but put the upgrade hook in place and test it with a fake version-0 payload.

Endpoints:
- `GET /api/projects/{id}/settings`
- `PUT /api/projects/{id}/settings` — replaces the whole object; validation errors use `validation_failed` with field paths.

### 2. `project_rules` (owned table, soft-deleted)
Author-declared waivers that apply to the whole project, e.g. "do not question how high they can leap".

| Field | Notes |
| --- | --- |
| id, owner_id, project_id, created_at, deleted_at | Per `AGENTS.md` rules 3 and 9. `owner_id` is set from the project's owner, never from the request |
| text | 1–500 characters |
| applies_to | Nullable string. A review check name (e.g. `logic`, `setting`, `knowledge`); `null` means all checks. Validate against a fixed list in code: `logic`, `setting`, `knowledge`, `motive`, `providence` |

Endpoints: `GET/POST /api/projects/{id}/rules`, `PATCH/DELETE /api/projects/{id}/rules/{rule_id}` (delete = soft delete). Paginated list, newest first.

### 3. Shared rule for project children (applies to this and every later project-scoped table)
- Creating a child of a project first loads the project through `OwnedRepository`; a missing, deleted or foreign project answers 404.
- Children of a soft-deleted project answer 404 even if not themselves deleted.
- Put this in one helper (e.g. `ProjectChildRepository`) so Tasks 006 and 007 reuse it.

## Tests required

- Settings: defaults on a new project; valid round trip; every validation error case (unknown field, unknown genre, duplicate genre, `other` without `genre_other` and the reverse, too many genres, too-long theme, bad rigour value); version-upgrade hook.
- Rules: CRUD, `applies_to` validation, soft delete hides the rule, pagination order.
- Project children: creating a rule under another user's project → 404; under a deleted project → 404; existing rules of a deleted project → 404.
- `project_rules` registered in the isolation suite; the registry-completeness test passes.
- Locale: every new error message key exists in `en.json` and `zh-CN.json`.

## Acceptance criteria

- A user can set a project's theme, genres, forms and rigour, and add, edit and remove project rules; another user sees none of it.
- Migration runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Using rules or settings in any review (later tasks). Genre templates for entity fields (later). Frontend.
