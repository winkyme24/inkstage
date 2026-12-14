# Task 102 — Run the core suite with installed extension tables

> 中文摘要：为 CI 安装的示例扩展添加一张项目子表。替换扩展入口点的测试统一暂存已安装扩展的表，并在测试后恢复。用 SQLite 和 PostgreSQL 验证安装后的完整核心测试套件。

**Design:** [Extension points](../design/extension-points.md#13-versions-and-tests) and [Task 096](096-suite-with-extension.md).

**Review:** Coordinator review.

## Scope and acceptance

- Add an owned project-child table, migration, route and isolation contribution to the installed sample. Reproduce the suite failure before fixing it.
- Use a shared fixture to set aside and restore installed extension tables when tests replace extension discovery. Report any product fault separately.
- Include the loader and extension-data tests in the existing installed-wheel CI step, targeting about a minute per database. Record full-suite runs with the wheel installed on both databases in the PR.
