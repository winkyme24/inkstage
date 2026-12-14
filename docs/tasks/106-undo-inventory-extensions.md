# Task 106 — Classify installed extension JSON in the undo inventory

> 中文摘要：核心继续严格核对自己的 JSON 栏位。扩展须通过隔离测试入口逐一声明 JSON 栏位，并说明快照为何不含实时引用；撤销可能移除的目标在提供扩展钩子前不得被实时引用。检查测试套件中的其他封闭清单，并在两种数据库上验证安装扩展后的完整套件。

**Design:** [Extension points](../design/extension-points.md#13-versions-and-tests) and [Task 102](102-suite-with-extension-tables.md).

**Review:** Coordinator review.

## Scope and acceptance

- Require declarations for extension JSON columns and reject live references to targets that adoption undo can remove until the core offers a hook.
- Audit closed inventories of tables, columns, routes, errors and locales. Scope core inventories to the core and use extension declarations where the checks apply to both.
- Exercise historical downgrades in an isolated core schema. Give the installed sample a foreign key to scene versions to verify that a downgrade leaves extension dependencies intact.
- Give the installed sample a declared JSON column. Run the undo inventory in the installed-wheel CI step and record full installed-suite results for SQLite and PostgreSQL in the PR.
