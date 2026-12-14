# Task 100 — Project deletion waits

> 中文摘要：查明删除项目相关测试在 CI 中偶发超时的原因，验证运行可正常停止并结算，排查测试套件中的同类等待。

**Review:** Coordinator review.

## Goal

Find why project deletion tests time out intermittently and fix the cause.

## Scope

- Trace deletion, cancellation after commit and run settlement. Check the failing CI attempts against that path.
- If CI scheduling pauses cause the failures, use active loop time for affected test waits and review equivalent waits across the backend suite.

## Tests and acceptance

- Verify rollback, cancellation and settlement on SQLite and PostgreSQL.
- Record the failure evidence and how the fix was verified in the PR.
