# Task 049 — Help runs and results

> 中文摘要：在脉络中按整条、节点或选段发起求助，跟踪进度并阅读结果。作者可以标记和记录结果、送入点子池，以及取消或删除求助记录。

**Prerequisites:** F8 of the [frontend design](../design/frontend.md), F6 outline editing, and the typed help API. Follow the [visual specification](../design/visual.md) and [supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Screen contract

- Keep the project outline route `/p/:project` and its existing navigation entry (`outline`, project area, order 10, `outline:navigation`). Optional query parameters identify a node or a stretch and an open run within that one screen.
- Use the `assist` locale namespace for the help region. Keep run queries under the project `runs` key family, with detail and history keys in `src/features/assist/keys.ts`.
- Reuse the shared form fields, dialog, card picker, notice, option card and region states. Keep the tool menu beside its outline excerpt and use a single shared query-cache poller.

## Scope

1. Publish a selection contract for F7 and use the server's tool catalogue and readiness for the help menu.
2. Start each available F8 tool from its valid selection, keep failed inputs, and present only server-supplied cost information. Resume active runs after reload and offer explicit cancellation.
3. Show history, statuses, anchors, costs, options and all six reasons, answers, findings, figures and orderings. Support item state and notes, sending options to the idea pool, and erasing runs.
4. Keep adoption and starting pasted-outline import for F9.

## Tests and acceptance

Test tool availability, typed payloads, polling intervals and terminal states, unknown write outcomes, and the main screen states with accessibility checks. Verify the built app on Windows against a temporary local server using invented fixtures, in both interface languages and at the two reference sizes.
