# Task 036 — Shared web screen patterns

> 中文摘要：补齐后续页面共用的列表、编辑框架、表单、对话框、反馈和导航模式，让页面可以各自开发并沿用同一套视觉与键盘交互。

**Prerequisites:** [Task 027](027-web-shell.md), [Task 031](031-web-skin.md) and the [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review.

## Scope

1. Add the shared list, pagination, editor and save state, form sections, dialog and confirm dialog, table, action menu, notice, empty state, search, tag input, disclosure, project and account page frames and sub-navigation.
2. Use plain props for rows, labels, state and callbacks. Include loading placeholders, empty and failure states where applicable. Keep one Radix-based dialog and put confirm behavior on top of it.
3. Keep fixtures out of the production build. Feature tasks supply screen content, persistence, routing and data fetching.

## Tests required

- Exercise each pattern with both interface locales and long Chinese text. Verify the accessible names, states and keyboard paths.
- Run the dialog in a browser with the production CSP. Check focus trapping, Escape, focus return and CSP console output.
- Run frozen install, lint, type checks, tests and production build on Windows. Capture component screenshots outside the repository.

## Out of scope

Product pages, feature routes, project scope, query keys, notification delivery, the shared test harness and backend changes.
