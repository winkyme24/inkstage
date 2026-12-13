# Task 033 — Adopt again after undo

> 中文摘要：撤销采纳后，作者可以再次选用同一方案，或试用同一次求助生成的其他方案。精确恢复的节点保留可供旧方案匹配的版本，实际版本号继续递增；新的编辑仍会使旧方案失效。

**Prerequisite:** Task 025 (PR #60). Read `docs/design/adoption-undo.md`.

**Review:** coordinator review, then architect final review.

## Scope

1. Implement section 5. Add nullable `outline_nodes.same_as_revision` in an add-column migration. Use effective revisions in manifests, adoption checks and undo classification. Exact undo restorations preserve the earlier effective revision and raise the actual revision. Other revision-raising writes clear the equivalence in the same statement.
2. Version stored undo reports and keep existing reports readable. Add guards for new node and card references and for revision changes in the outline and entity stores.
3. Address the remaining review findings from PR #60 where they fit and apply the architect's follow-up gap placement decision. Regenerate the web API files if its contract changes.

## Tests required

Cover the section 9 readoption cases, stacked anchor fixes, repeated undo cycles, manifests created before the change or during an adoption, and migration upgrade and downgrade on both databases.

## Acceptance criteria

Ruff, Ruff format check, mypy, Alembic check and the tests pass. CI is green on SQLite and PostgreSQL.

## Out of scope

UI, redo, and the trash restore feature.
