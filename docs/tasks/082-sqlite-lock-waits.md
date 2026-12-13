# Task 082 — SQLite write lock waits

> 中文摘要：统一 SQLite 写入的事务和等待方式。写入冲突时先等待，超时则提示稍后重试。长时间写入期间仍可读取已提交的数据，模型调用不会因数据库繁忙而自动重发。

**Review:** Coordinator review, then architect final review for session handling.

## Scope

- Trace contention in assist enqueue, sign-in and concurrent imports. Check deferred transactions, connection setup and the duration of write transactions.
- Route SQLite writes through the shared immediate transaction and keep WAL reads independent. Add a regression test that detects a route writing outside the shared transaction.
- Return a translated retryable error when the wait expires. Verify rollback and preserve the rule against repeating a provider call.
- Compare the same load before and after with 40 concurrent writers and one SQLite file. Check responses and persisted writes. Keep PostgreSQL transaction behavior.

## Findings

A deferred SQLite transaction that reads before writing can lose its snapshot to another commit. SQLite rejects the upgrade with `SQLITE_BUSY_SNAPSHOT` because waiting cannot make that snapshot current. `BEGIN IMMEDIATE` acquires the write lock before the transaction reads. [SQLite transaction isolation](https://www.sqlite.org/isolation.html)

The reported routes already used immediate transactions. Under load, each still checked out a connection before competing for SQLite's single write lock. SQLite's busy handler belongs to each connection. The app now queues local writers before they borrow a connection. A request has up to 20 seconds to acquire the transaction, including up to five seconds once it reaches the head of the queue. WAL readers continue using committed snapshots. [SQLite busy handlers](https://www.sqlite.org/c3ref/busy_handler.html)

The acquisition limits give back elapsed time when an event-loop heartbeat runs at least 50 ms late, with one heartbeat for pending work to resume. SQLite still applies its own busy timeout to contention with an independent connection. In a local reproduction, a 551 ms pause during the sole `BEGIN IMMEDIATE` attempt exceeded a shortened 250 ms deadline and was reported as busy with no SQLite lock error. The CI failure also occurred in startup, before the migration test had begun on its fresh database copy.

When lock acquisition runs out of time before an author write, the API returns translated HTTP 503 with code `database_busy`. The draft remains local and automatic saves retry after a pause. Model results use a separate completion path. Metering retries lock acquisition for up to three minutes with the response still in memory. If that window expires, it records the attempt with unknown usage when SQLite next accepts writes, then completes the result. Orderly shutdown waits for those writes and run finalization.

The bundle endpoint parses the upload before starting its transaction. Persisting the bundle remains atomic. Moving more preparation outside the lock and batching scene version inserts remain follow-ups. The current import resolves version ancestry and inserts versions individually within the transaction.

## 40-writer comparison

The test submits sign-ins, project and rule creation, ideas, cards, outline nodes, scenes, bundle imports and an assist enqueue with a fake provider. Each of the five bundle imports contains 100 ideas. A read verifies the previous committed project name while a write lock is held.

| Build | Time to respond to all 40 writes | Results |
| --- | ---: | --- |
| Before, first run | 8.145 s | 36 successful requests and four HTTP 500 responses with SQLite `SQLITE_BUSY` |
| Before, repeat | 5.173 s | 40 successful requests with no SQLite lock errors |
| After, first run | 4.651 s | 40 successful requests with no SQLite lock errors |
| After, repeat | 3.842 s | 40 successful requests with no SQLite lock errors |

On SQLite, run `uv run --locked pytest -q -s tests/isolation/test_sqlite_lock_waits.py` from `server/`. These are local observations under shared machine load. Both runs of the fix confirmed the returned records and all 500 imported ideas.
