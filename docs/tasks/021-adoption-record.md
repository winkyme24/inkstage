# Task 021 — Adoption records and the `picked` fix

> 中文摘要：每次采纳在同一事务中记下一条记录，只保存编号、状态、版本和位置，不保存正文。是否已采纳由有效记录决定，「已选」仍可作为作者的标记。本任务提供采纳历史的列表和详情，并为后续撤销保留所需数据。

**Prerequisite:** PR #51 merged. Read `docs/design/adoption-undo.md`.

**Review:** coordinator review, then architect final review for the owned table and migration.

## Scope

1. Implement design sections 1–3. Add `assist_adoptions` in migration `0012`, with a partial unique index for active items on SQLite and PostgreSQL. Every adopting tool writes a versioned record in its adoption transaction, including orderings with no moves. Read a replaced gap's live siblings before creating any nodes. Record every anchor fix request, including when the anchor is already fixed. The recorded effective revision before a change is the current `revision` in this step.
2. Implement the `assist.already_adopted` rules and `params.adoption_id` from section 5. The legacy fallback applies only to items with no record, including undone records.
3. Implement sections 6–7. Preserve records on erasure, omit them from bundles, scope reads by owner and project, expose item `adoption_id`, and protect an actively adopted item's state while allowing note edits.
4. From section 8, add `adoption` to the adopt response, add paged `GET /adoptions` and `GET /adoptions/{id}` without preview, and apply the item PATCH rule. Correct D1 and the already-fixed anchor example in section 9.

## Tests required

Cover the step 1 record effects, enumerate every adopting tool, test `picked`, erasure, ownership and route isolation, bundle export and import, DEBUG logs, and migration upgrade and downgrade on both databases.

## Acceptance criteria

Ruff, Ruff format check, mypy, `alembic check` and the tests pass. CI is green on SQLite and PostgreSQL.

## Out of scope

Undo, classification and preview, `same_as_revision`, and UI.
