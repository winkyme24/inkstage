# Task 028 — Typed API responses

> 中文摘要：为实体、用量和试验台补齐接口响应类型，在接口文档中发布各工具的结果格式和界面使用的枚举。运行失败时按阅读者的语言返回原因，登录后可查看各辅助工具支持的锚点、使用的档位及当前是否可用。

**Design:** B1 in [frontend design](../design/frontend.md), sections 6.4, 6.6, 7 and 13.

**Review:** coordinator review only.

## Scope

1. **Generate API types (G5a).** Add response models for entities, usage and playground. Publish named schemas for each assist item content model and each enum shown in the web interface, including query parameters. Export OpenAPI with `python -m app.cli openapi`.
2. **Translate run errors (G12).** Include `error_message` on runs, translated for the reader at response time.
3. **List assist tools (G14).** Add signed-in `GET /api/assist/tools` with each tool's supported anchors, tier and current routing readiness.
4. Regenerate both committed API files, remove the handwritten TypeScript types, and update the English and Simplified Chinese labels.

## Tests required

- Compare existing endpoint JSON with its prior shape, allowing for the new run field.
- Verify named schemas, run error localization, tool readiness and route completeness.

## Acceptance criteria

Run Ruff lint and format checks, mypy, backend tests and web checks before opening the PR. CI passes on SQLite and PostgreSQL.
