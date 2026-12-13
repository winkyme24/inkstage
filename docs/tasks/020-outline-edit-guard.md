# Task 020 — Guard outline edits and flag oversized bundle exports

> 中文摘要：修改、移动或删除大纲节点时，客户端必须提交读取时的修订号，避免多个窗口互相覆盖。项目完整导出照常提供下载。如果文件大小或记录数量超出导入上限，响应头会列出超限的项目。

**Prerequisite:** Tasks 009 and 015 merged. Read the entity revision check and the bundle import limits. No migration or new dependency.

**Review:** coordinator review only.

## Scope

1. **Require the base revision for outline edits.** PATCH and move require `revision` in the request body. DELETE requires it as a query parameter and checks the revision of the requested node only. Descendant revisions do not prevent subtree deletion. Check the owned node under the project write lock before any mutation. A stale revision returns 409 `revision_conflict` without writing. The revision is request metadata, so a no-op PATCH keeps the same revision. Direct store callers in adoption, arrange and import retain their existing checks. Update repository clients and use conflict wording that fits cards and nodes in both locales.
2. **Report import size limits on bundle downloads.** Include the `Inkstage-Import-Exceeds` header when the full bundle exceeds the byte limit or any of the import record limits. The comma-separated names are `bytes`, `rules`, `entities`, `entity_revisions`, `outline_nodes` and `ideas`. Use the existing import limit definitions. Keep the download complete, omit the header within the limits and for Markdown, and log no content. Document the header in the server README.

## Tests required

- PATCH, move and DELETE reject a stale revision with 409 `revision_conflict` and leave the row unchanged. A current revision succeeds with the existing revision behavior. A missing revision returns 422.
- Two changes based on the same revision cannot both overwrite the node. Another owner's node returns 404 for both matching and stale revisions.
- Use small patched limits to exercise exports at and above the limits. Verify the exact header names and complete response body in both cases.
- Existing suites pass.

## Acceptance criteria

Open the PR after running Ruff lint and format checks, mypy and tests. CI passes on SQLite and PostgreSQL. Each scope item has its own commit after this task file.

## Out of scope

Outline revision history, undo, UI work, changes to import limits and changes to the bundle format.
