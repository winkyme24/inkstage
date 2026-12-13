# Task 055 — Approved look for shared web patterns

> 中文摘要：按定稿调整共用外壳、页面、表单、编辑框架、列表和反馈，先交付可合入的共用组件，再用脉络首屏复核排版。

**Prerequisites:** [Task 036](036-web-patterns.md) and the [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review, with the designer's check.

## Scope

1. Deliver the shell and page frames, then fields and editor frames, then the remaining shared patterns. Publish migration notes for screen workers.
2. Apply the approved layout to the main region, project and account frames, header actions, dialog actions, inline receipts, selection rows, cover controls and illustrated empty states. Add opt-in layouts for manuscript fields and outline metadata.
3. Verify the shared patterns in the browser and capture screenshots outside the repository. Apply them to the first outline screen on its feature branch.

## Tests required

- Cover accessible names, focus, narrow and wide layouts, text growth, and in-place feedback.
- Run lint, type checks, unit tests, the production build and browser smoke tests.

## Out of scope

Backend behavior, new route capabilities and the outline help screen.
