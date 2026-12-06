# Task 010 — Export, import, and project tags

> 中文摘要：导出与导入，加项目设置里的 tags。作者随时可以把项目（或某段脉络、选中的人物卡）导出成两种形式：给人看、能贴到别处的 Markdown，和能原样导回的项目文件（bundle）。bundle 导入为调用者名下的新项目，所有 id 重新生成、内部引用全部重映射，指向外部的引用丢弃并报告，内容用与普通接口相同的规则校验。导出绝不包含密钥、用量花费、求助记录或任何他人数据。项目设置升级到第 2 版，新增最多 20 个作者自定的短标签。不调用模型，不做界面。依据 `docs/design/outline-and-assist.md` D9、第 9 节和第 16 节第 2 步。

**Prerequisite:** Tasks 009–012 merged (all are). Runs in parallel with Task 013. **Read `AGENTS.md` (rules 1, 3, 7, 9), `docs/design/outline-and-assist.md` (D9, §9, §14 "Export and import"), and `app/services/project_settings.py` first.**

**Review:** creates owned rows in bulk → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

Come and go (design D9): an author can take everything they made out at any time, read it elsewhere, and bring it back to continue with nothing lost.

## Scope

### 1. Settings `tags` (schema version 2)

- `ProjectSettings` gains `tags`: 0–20 short labels in the author's own words, each 1–50 characters, trimmed, unique case-insensitively (casefold, first spelling kept — same rule as idea tags).
- `schema_version` becomes `2`. Version 0 and 1 payloads are upgraded **in memory on read** through the existing upgrade hook (`tags: []`); the stored value changes only on `PUT`, which accepts version 2 only. Read settings only through `ProjectSettings.from_storage`.

### 2. Export — `GET /api/projects/{project_id}/export`

Query: `format` = `markdown` | `bundle`; `scope` = `project` (default) | `node` (with `node_id`: that node and its subtree) | `entities` (with repeatable `entity_id`). For `bundle`, `history=true` adds entity revision history. Returned as a file download (`Content-Disposition: attachment`), UTF-8.

**Markdown** (for reading and pasting elsewhere):
- Title and writing language; theme, genres and tags if set.
- The outline as nested headings / lists in tree order, each node with its state, a pin marker and its purpose and body; unplaced nodes in their own section.
- Cards as sections by kind (character, place, faction, item, lore), with their fields in readable form; references shown by name, missing ones marked.
- Ideas as a list with their tags and status.
- Scope `node`: only that subtree (plus the cards it references); scope `entities`: only those cards.
- Labels in the Markdown (section headings, "fixed", "pinned" …) use the **requesting user's interface locale** through the backend locale files.

**Bundle** (for coming back): one JSON document:
```
{ "format": "inkstage.bundle", "format_version": 1, "exported_at": …, "scope": …,
  "project": {name, writing_language}, "settings": {...current version...},
  "rules": [...], "entities": [...], "entity_revisions": [...]?,
  "outline_nodes": [...], "ideas": [...] }
```
- Each record keeps its bundle-local `id` so references inside the bundle can be remapped on import; owner ids, project ids and timestamps other than `created_at` are **not** included.
- Scope `node`: that subtree (with the subtree root's parent dropped) and the entities its nodes reference; no rules, ideas or settings. Scope `entities`: those entities only.
- **Never exported, in any format or scope** (tested): credentials or anything from them, usage and cost records, actions, model calls, assist runs and items, audit entries, `owner_id`, other users' anything. Ideas' `verification` content is not exported in this version.
- Soft-deleted records are not exported.
- Outline nodes are exported without `origin_item_id` and without `revision` (assist runs are not in a bundle); on import every node starts at revision 1 with `origin_item_id` null. Ideas are exported without `verification`.

### 3. Import — `POST /api/projects/import`

- Body: a bundle (JSON). Size limit **20 MB**, checked before parsing (`import.too_large`, 413).
- `format` must be `inkstage.bundle`; `format_version` newer than this release supports → `import.unsupported_version` (422) with `{supported}` in params; older supported versions are upgraded first.
- Creates a **new project** owned by the caller (name from the bundle; the client may override with `name`). Settings go through `ProjectSettings` validation; rules, entities, ideas and nodes are validated by **the same Pydantic models as the ordinary endpoints** (no import-only shortcuts), so a hand-edited bundle is checked like any other input.
- **Every id is regenerated.** Every reference inside the bundle is remapped: outline `parent_id` and `entity_ids`; character `relations[].entity_id`; place `parent_place_id`; item `initial_holder_id`. A reference whose target is not in the bundle is **dropped** and reported. Reference kinds are checked as on ordinary writes (a relation to a place is invalid, not dropped).
- Outline invariants hold after import (depth, no cycles, unplaced without parent); positions are reallocated with gaps, order preserved.
- Entity revision history, if present, is imported as revisions in order with the current entity at the last revision; restoring works afterwards. Without history, each entity starts at revision 1 as on create.
- **One write transaction, everything through the repositories and stores** (rule 3): create the project through the project repository, then use `project_writer()` / the stores for the children. No `unscoped()`, no bulk inserts that bypass the session guards. All or nothing: any validation error rolls back the whole import and returns `validation_failed` with the bundle path of the first errors (no echo of content).
- Response `201`: `{project_id, counts: {...}, dropped_references: [{record, field, target}]}` — `record` and `target` are bundle-local ids, never content.
- Merging into an existing project is out of scope (backlog).

### 4. Text fields

Use Task 008's shared text type where it exists; otherwise follow the existing models. Tags follow §1.

## Tests required

Design §14 "Export and import", on both engines:
- Round trip: create a project with settings (incl. tags), rules, entities of every kind with references between them, a nested outline with unplaced and pinned nodes and entity links, ideas; export bundle; import; the new project equals the original in content (compare normalised), with **every id new** and **every internal reference pointing at the new ids**.
- With `history=true`, revisions are carried over and the newest equals the entity.
- Scope `node`: the subtree and the entities its nodes reference; the subtree root becomes a root on import; references from those entities to entities not exported are dropped and reported.
- Scope `entities`: references to non-selected entities are dropped on import and reported.
- A reference outside the bundle is dropped and reported; a wrong-kind reference is a validation error.
- Tampered bundle: unknown field, over-long text, invalid kind, a cycle in `parent_id`, depth over 4, duplicate ids → `validation_failed`, nothing written.
- Newer `format_version` refused with the supported version; over 20 MB refused before parsing.
- **No forbidden data:** with credentials, model calls and usage present for the user, neither format of any scope contains credential labels or masked keys, `_nusd` values, action ids, owner ids or another user's data (assert on the raw output).
- The importing user owns every created row; importing another user's exported bundle creates rows owned by the importer only and does not touch the original.
- Exporting another user's project, node or entity → 404.
- Settings: version 1 payload reads as version 2 with `tags: []`; PUT accepts version 2 only; tag normalisation and limits.
- Markdown export: headings in tree order, state and pin markers, labels in `en` and `zh-CN` by the user's locale.
- Isolation: export and import routes covered by route completeness.
- No content in logs at DEBUG.
- Locale keys for every new error in both languages.

## Acceptance criteria

- An author can export a project (or a stretch of outline, or chosen cards) as Markdown to read or as a bundle, import the bundle on the same or another Inkstage server, and continue with everything intact.
- No migration (settings are JSON). CI green on both databases.

## Out of scope

Merging a bundle into an existing project; importing cards or outline from free text (`import_outline` is design step 3); Word/EPUB/PDF formats; assist runs in bundles; any model call; the frontend.
