# Task 035 — Restore deleted cards, ideas, rules and projects

> 中文摘要：作者可分页查看已删除的卡片、灵感、规则和项目，并逐项恢复。恢复卡片会新增一条修订，并重新检查地点的父级链。项目恢复后，原先单独删除的内容仍留在回收站。

**Design:** B12 and G8b in the [frontend design](../design/frontend.md), sections 4.8, 7 and 13. See also [Adoption records and undo](../design/adoption-undo.md) and the backlog entry “Undelete must re-check place cycles.”

**Review:** coordinator review only.

## Scope

1. Add `deleted=true` to the project, entity, idea and rule collections. The filter returns restorable records only, with deletion times, newest deletion first and existing offset/limit paging. Entity search and kind filters also apply to trash. Idea trash includes both statuses by default and supports the existing filters.
2. Add `POST …/{id}/restore` to all four resources. Restore the same row and return its live representation. Repeating a successful restoration returns 404. Access to child resources, including trash, requires a live project. Child deletion flags stay in place when a project is deleted or restored. Deleting a project interrupts pending assist runs so a late result cannot add children after the deletion.
3. Restoring a card appends a revision using the existing snapshot format. Preserve its saved references and resolve unavailable targets as missing. Recheck the live parent chain when restoring a place and reject a cycle without restoring the place or adding a revision.
4. Keep cards removed by adoption undo out of the trash. Undo removes only untouched, unreferenced adopted cards. Recovering those cards here could duplicate a card on readoption. A card explicitly deleted by the author remains recoverable. Its new revision protects the restored card during a later adoption undo, and its live references participate in the undo's existing checks.

## Tests required

- List, page and restore each resource. Cover repeated and concurrent restores, project visibility, isolation and route completeness.
- Cover card revision history, gone references, cycles through a deleted place, and cards deleted manually or by adoption undo.
- Regenerate the OpenAPI contract and TypeScript types. Run Ruff lint and format checks, mypy, the SQLite and PostgreSQL suites, and the web checks.

## Out of scope

Trash UI (F16), outline trash (B9), permanent deletion, and schema migrations.
