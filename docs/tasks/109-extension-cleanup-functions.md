# Task 109 — Drop extension trigger functions in test cleanup

> 中文摘要：在 PostgreSQL 上清理已安装扩展的表结构时，同步删除由 `append_only()` 创建的触发器函数，使包含只追加表的扩展可以在同一 PostgreSQL 数据库上连续运行多次测试会话，并补充相应的 PostgreSQL 测试。

**Design:** [Extension points](../design/extension-points.md#13-versions-and-tests) and [Task 102](102-suite-with-extension-tables.md).

**Review:** Coordinator review.

## Scope and acceptance

- Update `remove_extension_schema` in `server/tests/conftest.py` so that, on PostgreSQL, it also drops the trigger functions created by `append_only()` for each removed extension table using `DROP FUNCTION IF EXISTS` and reusing `function_name()` from `server/app/db/migrations/append_only.py`.
- Keep `append_only()` unchanged (do not switch to `CREATE OR REPLACE` and do not add a second trigger mechanism).
- Add a PostgreSQL test (skipped on SQLite) that installs a sample extension with an append-only table, removes its schema via `remove_extension_schema`, and installs it again without error.
