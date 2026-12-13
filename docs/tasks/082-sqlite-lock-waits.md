# Task 082 — SQLite write lock waits

> 中文摘要：统一 SQLite 写入的事务和等待方式。写入冲突时先等待，超时则提示稍后重试。长时间写入期间仍可读取已提交的数据，模型调用不会因数据库繁忙而自动重发。

**Review:** Coordinator review, then architect final review for session handling.

## Scope

- Trace contention in assist enqueue, sign-in and concurrent imports. Check deferred transactions, connection setup and the duration of write transactions.
- Route SQLite writes through the shared immediate transaction and keep WAL reads independent. Add a regression test that detects a route writing outside the shared transaction.
- Return a translated retryable error when the wait expires. Verify rollback and preserve the rule against repeating a provider call.
- Compare the same load before and after with 40 concurrent writers and one SQLite file. Check responses and persisted writes. Keep PostgreSQL transaction behavior.
