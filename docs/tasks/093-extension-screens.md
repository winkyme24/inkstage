# Task 093 — Extension screens

> 中文摘要：在构建时接入扩展页面、导航和双语文案。只有扩展声明了需要查询的功能时，网页才按登录会话读取功能状态。项目导入导出页根据服务器报告提示如何导出扩展结果。

**Design:** E3 of [Extension points](../design/extension-points.md), sections 1, 2, 5, 7, 11, 12, 13 and 14, and [Frontend](../design/frontend.md) section 10.

**Review:** Coordinator review.

## Goal

Let a build include operator-provided extension screens while keeping the public app standalone.

## Scope

- Add the ignored overlay directory, route and locale discovery, import boundaries, and a typed API client factory. Export the two core discovery endpoints in the checked-in API contract.
- Keep the first successful feature lookup per signed-in session when a registration names a feature. Retry failed lookups with backoff, on focus and on reconnect. Keep reported entries visible in every state. Handle `feature.locked` in the shell.
- Query extension discovery on the transfer screen and show the export sentence when any installed extension stores project data.
- Keep a sample overlay under the web tests.

## Tests

- Check that public builds omit overlay code, make no feature request, and register no core feature names. Verify that only the overlay README is tracked.
- With the sample overlay, render its route and bilingual copy, check navigation with every reported state and with an unknown feature, and reject incomplete locale files and forbidden imports.
- Exercise account changes, discovery failure, the transfer sentence, and the core OpenAPI export without extension routes.

## Acceptance

- Lint, type check, tests and smoke tests pass without an overlay.
- The public build against a server without extensions behaves as before.

## Out of scope

Slots inside core screens, real extension screens, and backend extension data support.
