# Task 025 — Undo an adoption

> 中文摘要：作者可以预览并撤销一次采纳。撤销只移除或恢复采纳后未改动的内容；遇到后续编辑、引用或叠加采纳时，先说明哪些内容会保留，再由作者确认部分撤销。

**Prerequisite:** Task 021 (PR #54). Read `docs/design/adoption-undo.md`.

**Review:** coordinator review, then architect final review for bulk removal and restoration of the author's nodes.

## Scope

1. Implement section 4 and the step 2 portions of sections 5–8. Classify effects, preview active adoptions, and undo under the project lock in one transaction. Restore replaced gaps through the outline store and return a content-free report. Translate new errors in English and Simplified Chinese.
2. Preserve cards referenced by replaced nodes. Inherit a previous anchor change only from a shared undo, with kept outcomes taking precedence. Expose whether a null gap parent was originally absent or has disappeared.
3. Load only the run metadata required by the adoption list. Cover tools that build options in code in the enumeration test.
4. Resolve detail ids through the owner- and project-scoped stores, including tombstones, and give each resolved effect a status. Give the gap a dedicated response model. Scope the API's text-free guarantee to the adoption history and undo endpoints.
5. Read related adoption records under the project lock without adding columns. Set `undone_at`, `undo_report`, and `updated_at` in one write. Version any new effect metadata and retain the version 1 reader.

## Tests required

Cover the step 2 cases in section 9, including full outline restoration for every adopting tool, stacked and shared effects in both orders, a card used by a kept node, missing and deep gap parents, concurrent undo, rollback on failure, isolation, and content-free responses and logs.

Cover list and detail counts for changed and already-fixed anchors, replacing a first, last, or only top-level gap through a node anchor, the composite foreign key rejecting an item from another project of the same owner, and the legacy `assist.already_adopted` error with no `adoption_id`.

## Acceptance criteria

Ruff, Ruff format check, mypy, `alembic check` and the tests pass. CI is green on SQLite and PostgreSQL.

## Out of scope

Migrations, `same_as_revision`, readoption across changed revisions, and UI.
