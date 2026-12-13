# Task 058 — Help adoption and undo

> 中文摘要：在求助方案中编辑将写入脉络的节点，确认实际写入位置后采纳。已编辑的草稿可恢复。作者可从求助结果和采纳记录查看撤销预览，保留改过的节点并撤销其余部分。

**Prerequisites:** F9 of the [frontend design](../design/frontend.md), F8 help runs and results, and the merged adoption and undo API. Follow the [visual specification](../design/visual.md) and [supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Screen contract

- Extend the Help region on the existing `/p/:project` outline route. Keep the project navigation entry at order 10 with label `outline:navigation`. Run selection uses `?run=` and adoption history uses `?help=adoptions` with an optional `adoption` query parameter.
- Use the `assist` locale namespace. In `src/features/assist/keys.ts`, use `keys.projectData(id, "adoptions", ...)` with `history` and the offset, `active` and the item ID, or `detail` and the adoption ID. Reuse `runKeys` in the same file. Card reads for the node editor use `keys.projectData(id, "cards", ...)` with `assist-detail` and the card ID, or `assist-picker`, search and page. Invalidate outline, cards, adoptions and runs after adoption or undo.
- Reuse the Help option and reason views, shared dialogs, fields, card picker, notices, region states and pagination. Keep the writing and undo actions next to their explanations.

## Scope

1. Offer pasted outline input on the empty outline and at eligible places. Use the help run flow for pasted outlines and keep input through failures.
2. Prepare editable nodes from options for importing an outline, free questions, bridging, justifying, fleshing out and grounding emotion. Show how many nodes the author will write, where they will land and whether a gap will be replaced. Store edited nodes through the existing draft store.
3. Confirm adoption with a separate question when the outline has changed. Keep the draft when the anchor has changed or the write fails. Explain why options cannot be adopted when there is no valid place to write.
4. Open undo from the run or the newest-first adoption list. Load detail only when opened. Show which effects would be removed or kept and why, where a gap can return, and when another adoption must be undone first. An edited-content conflict offers to undo the remaining changes. Keep dialog errors in the dialog.

## Tests and acceptance

Cover adoption placement, editable drafts, changed outline and anchor, non-adoptable options, undo preview, edited content and both entry points. Use the real temporary test server to paste an outline, adopt, edit a node and undo while keeping that node. Run Windows install, lint, type checks, tests, build and smoke. Compare screenshots in English and Simplified Chinese at 1366 × 768 and 1920 × 1080 with the approved design.

## Out of scope

Adopting cast proposals or arrangements, acting on findings, provider calls and unrelated outline changes.

## Follow-ups

- Highlight newly adopted rows in the outline in addition to the existing adoption mark.
- Offer the adopted wording as a starting point when an author reopens an option after undo.
