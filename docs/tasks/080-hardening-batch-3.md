# Task 080 — Hardening batch 3

> 中文摘要：补齐删除项目时取消运行中任务、回收站卡片摘要和常规写入的回归保障。核对密码、会话查询和接口响应头的已有加固，并在小说导出合并后优化批量排版标记。

**Review:** Coordinator review, then architect final review for the session guard only.

## Scope

- Stop active model calls when their project is deleted. A rolled-back deletion leaves active work alone.
- Use the waiting SQLite write transaction for ordinary writes. Verify that a rename queued behind a writer succeeds.
- Refuse lone surrogates on sign-in and setup. Verify that the SQL guard rejects inline SQL literals and that API responses carry `nosniff`.
- Verify that the adoption list loads only the run and item columns it needs.
- Return summaries when listing deleted cards. Preserve the metadata needed to restore a card.
- After [PR #115](https://github.com/winkyme24/inkstage/pull/115) merges, batch a layout save that leaves out many scenes, preserving its grouping notices and reversal behavior.

## Tests

Cover each behavior with deterministic tests using the fake provider. Run the backend checks on SQLite and PostgreSQL in CI, and regenerate the web API types if the card response changes.

## Follow-ups

The stress and scene-generation polling timeouts remain under investigation. [PR #109](https://github.com/winkyme24/inkstage/pull/109) tracks the run completion lock ordering and diagnostics for the next failure.
