# Task 041 — Hardening batch 2 (review follow-ups, no migration)

> 中文摘要：禁止会话保护范围内的 SQL 字面表达式，删除项目时取消未完成的辅助运行，统一 SQLite 写请求的事务，拒绝孤立的 Unicode 代理码位，完善 HTTP 响应头与启动配置检查，并统一 URL 检查对数字地址的处理。

**Prerequisite:** Read `AGENTS.md` and the backlog entries “Ordinary write requests on SQLite” and “One write-session pattern”. **Adds no migration.**

**Review:** Coordinator review, then architect final review for item 1.

## Goal

Address the six hardening findings from recent reviews in one PR.

## Scope

Each item is its own commit.

1. **Session guard.** Reject raw expressions built with `literal_column()` wherever textual SQL is already forbidden. Convert existing uses to structured SQLAlchemy expressions.
2. **Project deletion.** Cancel queued and running assist runs when their project is deleted. Prevent subsequent model attempts and preserve the accounting for calls already sent.
3. **SQLite write requests.** Use the immediate write session for ordinary write requests. Verify that a project rename waits for an existing writer.
4. **User text.** Report `validation_failed` for lone Unicode surrogates in passwords and shared user text. Cover login, setup, and password changes.
5. **HTTP and startup configuration.** Add `X-Content-Type-Options: nosniff` to API responses. Treat empty environment settings as unset. Warn when the public URL disagrees with the effective allowed origins or cookie Secure flag.
6. **Offline outbound URL checks.** Apply the same address restrictions to numeric host spellings during offline and full validation.

## Tests required

Cover each item on SQLite and PostgreSQL where a database is involved. Use fake providers in assist tests and test numeric URL validation without network access.

## Acceptance criteria

CI passes on both databases. The schema needs no migration.

## Out of scope

Backlog edits and unrelated outline store or configuration changes.
