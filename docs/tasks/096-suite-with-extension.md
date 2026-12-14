# Task 096 — Run the core suite with an installed extension

> 中文摘要：修复安装扩展包后核心测试的失败。在 CI 中安装一个最小示例包，通过两个入口点验证路由注册、隔离测试和核心 OpenAPI 导出，并为并行测试固定参数编号。

**Design:** [Extension points](../design/extension-points.md), sections 2, 12 and 13.

**Review:** Coordinator review.

## Goal

Run the same core suite with or without an installed extension that contributes to the isolation registry.

## Scope

- Check route coverage after application startup and give tests of an empty extension environment explicit isolation.
- Keep the core OpenAPI export independent of installed extension routes and make ZIP-based pytest parameter IDs stable across workers.
- Add a CI check that installs a minimal sample distribution with both extension entry points and runs the affected tests and the isolation subset.

## Tests

- Run the core suite on SQLite and PostgreSQL without the sample installed.
- Run the affected tests and the isolation subset with the sample installed on both databases.

## Acceptance

- The signed-in sample route and its isolation allow-list entry are discovered through installed package metadata.
- Core OpenAPI paths still match the running application, and the export excludes extension paths.
- The extra CI check takes about a minute or less, and the ordinary suite retains all its checks.

## Out of scope

Product changes. Report any product fault exposed by the tests.
