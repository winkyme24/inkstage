# Task 097 — Preserve the return address after session expiry

> 中文摘要：查明会话失效并重新登录后网址查询参数偶尔丢失的原因，复现并修复。另查一次中文场景冒烟测试失败是否与此有关。

**Review:** Coordinator review.

## Goal

Return the author to the full address after signing in again.

## Scope

- Reproduce the intermittent shell failure and identify whether it affects the running app.
- Fix the cause with a regression test. Keep the change small alongside task 095.
- Investigate the Chinese scene smoke failure and change it only if it shares the cause.

## Tests and acceptance

- Compare repeated runs before and after the fix under the same CPU load and timer orderings.
- Verify that cache clearing and return navigation still work after session expiry.
- Report the reproduction counts, scene smoke findings and CI results.
