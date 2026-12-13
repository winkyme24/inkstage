# Task 073 — Adopt cast figures and act on findings

> 中文摘要：查看丰富群像提出的人物与卡片各字段，包括不公开的一面，核对是否已有同一人物或势力，再将节点与卡片一同采纳。推演检查的问题可留在记录里，也可从对应位置建空缺、继续求助或写成规则。

**Prerequisite:** F10 in [the frontend design](../design/frontend.md), F9 adoption and undo, and the cards screen.

**Review:** Coordinator review.

## Screen contract

- Extend Help on the registered `/p/:project` outline route and its `?run=` result selection. Keep the project navigation entry at order 10 with label `outline:navigation`.
- Use the `assist` locale namespace and the existing project keys for `runs`, `adoptions`, `cards`, `outline`, and `rules`.
- Reuse the option draft, adoption confirmation, undo detail, shared fields and notices. Show write errors in the opening dialog.

## Scope

1. Show the proposed card and node destinations before adoption. Require a choice when an existing name or alias matches and protect the existing card from edits or undo.
2. Give an outline finding a way to create an open node at its place, start the appropriate follow-up tool, or draft a project rule. The author decides when the finding is resolved.
