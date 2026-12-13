# Task 072 — Review and adopt an ordering

> 中文摘要：在脉络中并排查看原顺序与排序方案，逐项查看安放位置及理由，了解哪些碎片未安放、哪些变化会阻止采纳。确认后一次写入，撤销前可查看将放回的碎片和会保留的改动。

**Prerequisite:** F11 in [the frontend design](../design/frontend.md), [Task 019](019-arrange-context.md), and merged F9 adoption and undo.

**Review:** Coordinator review.

## Screen contract

- Extend Help on the registered `/p/:project` outline route. Keep the project navigation entry at order 10 with label `outline:navigation`. Open the run with `?run=` and undo detail with `?help=adoptions&adoption=`.
- Use the `assist` locale namespace. Reuse the feature's run and adoption keys, under the project resources `runs` and `adoptions`, plus the existing outline tree. Refresh them after a confirmed write.
- Reuse Help result cards, outline selection, notices, dialogs, pagination and the existing undo view.

## Scope

1. Compare the current outline with the proposed outline. Show placement reasons, new gaps, unplaced pieces and notes in readable groups without hiding the remainder of a long list.
2. Let the author exclude individual moves. Explain changed pieces or destinations before writing and keep any refusal inside the confirmation.
3. Use the existing adoption record and undo preview. Exercise a real adoption and undo and check that the server restores the shown order.
