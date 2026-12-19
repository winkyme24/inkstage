# Task 112 — Stabilize the outline adoption smoke test

**Review**: coordinator.

Diagnose the intermittent zh-CN adoption smoke timeout after dismissing the
settled-anchor confirmation. Fix the cause in the test or product, as appropriate,
while retaining the settle and keep-open paths and the existing timeout.

Run web lint, type checks, Vitest, and repeated local adoption smoke tests. Verify
the PR in CI and rerun the web-smoke job twice.
