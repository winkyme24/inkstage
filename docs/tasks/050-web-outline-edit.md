# Task 050 — Outline structure editing (F7)

> 中文摘要：在脉络中添加、移动、筛选和选段。删除子树后可立即放回，也能从最近删除中恢复。移动和删除保留节点草稿，涉及卡片通过共用选择器编辑。

**Prerequisites:** [Task 043](043-web-outline.md), the outline subtree restoration API and shared picker. Use the stretch state supplied by F8. Follow the [frontend design](../design/frontend.md) and [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Screen contract

- Keep the single `/p/:project` registration with optional `?node=` selection. Retain the project navigation entry `outline`, order 10, label `outline:navigation`, and the `outline` locale namespace.
- Keep keys in the feature's `keys.ts`. The live outline uses `[projectId, "outline", "tree"]`, full-text filtering uses `[projectId, "outline", "contents"]`, and the editor uses `[projectId, "outline", "node", nodeId]`. Trash pages use `[projectId, "trash", "outline", page]`, and the card picker uses `[projectId, "cards", "outline-picker", query, page]`.
- Reuse the outline editor, draft store, shared action menu, dialogs, region states and card picker.

## Scope

1. Create before, after or under a placed node, and create an unplaced node. Move by menu or keyboard, place an unplaced node and take a node out. Explain the four-level limit and use revision-checked requests.
2. Confirm subtree deletion with its descendant count and offer immediate restoration. Show deleted subtrees in Recently deleted and confirm restoration without promising the former position.
3. Keep keyboard focus predictable and preserve affected drafts. Refresh data after revision conflict and let the author choose again.
4. Select a start and later end among siblings. Filter the placed and unplaced lists by state, pin and text. Edit involved cards through the node draft.

## Tests and acceptance

- Cover placement, depth, move and delete conflicts, restoration, focus, stretch validation, filters, card drafts and a 2,000-node outline.
- Run frozen install, lint, type checks, tests, build and smoke on Windows. Verify both interface languages and both reference sizes with a real browser, mouse and keyboard and temporary server data. Compare screenshots of the main states to the approved visual references and keep the images outside the repository.

## Out of scope

Help tool execution, adoption and changes to the draft-store contract.
