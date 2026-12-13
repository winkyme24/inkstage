# Task 034 — Restore a deleted outline node

> 中文摘要：作者可查看项目脉络中手动删除的节点，并恢复一次删除涉及的整棵子树。此前单独删除的后代留在回收站。恢复优先使用原位置；原位置无法使用时，单个节点进入未定位区，有后代的子树移到顶层末尾，保留层级。

**Design:** B9 and G8a in the [frontend design](../design/frontend.md), sections 4.1, 4.8, 7 and 13. See also [Adoption records and undo](../design/adoption-undo.md).

**Review:** coordinator review only.

## Scope

1. Add `deleted=true` to the outline list. Return a flat array of deletion roots, ordered by descending deletion time and then descending ID, with the same `offset` and `limit` paging as the other trash lists. Each entry includes its deletion time and descendants. Paging and origin filtering apply to the roots, and `bodies=true` includes body and purpose. The live list retains its tree and unplaced sections.
2. Add `POST /api/projects/{project_id}/outline/nodes/{node_id}/restore`. Restore the deletion's root and descendants in one project-locked transaction. Previously deleted descendants stay in the trash. Each recovered node gets a new revision and clears `same_as_revision`. Repeating the request returns 404 once the deletion has been restored.
3. Keep the recorded position if it is free and is between the recorded siblings that are still present. This works when the author restores neighbouring deletions in either order. If that position is unusable, use the surviving anchors where possible. When both anchors survive in order, insert after the earlier one. With one surviving anchor, restore next to it. With neither anchor left, place the node before the first sibling at or beyond the old position. The old position is approximate after siblings are renumbered. A missing or unplaced parent, reversed anchors, or subtree that would exceed the depth limit triggers the fallback. An unplaced node or a placed leaf without a usable slot gets a fresh order number at the end of the unplaced list. The allocator also avoids slots reserved by active adoptions. A subtree goes to the end of the top-level tree because the unplaced list accepts only leaves.
4. Offer author-deleted adopted nodes. The new revision means a later undo treats restored content as the author's change and keeps it. Exclude nodes removed by undo so that manually restoring them cannot duplicate a subsequent adoption. A gap replaced by an active adoption remains reserved for undo. If a partial undo keeps the replacement in place, offer the old gap for restoration to the unplaced list so the author can recover its text and the replacement keeps its place. A gap that comes back and is then deleted by hand is an ordinary deletion.
5. Support existing manual deletions using their shared timestamps and saved positions, since older rows have no deletion group or sibling anchors. Exclude existing tombstones identifiable as effects of recorded adoptions or undos. Deletions that predate adoption records have no separate provenance for replaced gaps.

## Tests required

- Cover nested and separate deletes, a parent deleted later, sibling placement in different restore orders, the depth fallback, repeated and concurrent restore, and missing entity references.
- Cover adopted nodes and replaced gaps before and after undo, including after the author deletes a gap returned by undo and when a partially undone adoption's gap is recovered by hand.
- Cover cross-owner and cross-project isolation and register the restore route in the route-completeness suite.
- Run Ruff lint and format checks, mypy, tests against SQLite and PostgreSQL, and the web checks. Regenerate and commit the OpenAPI contract and TypeScript types.

## Out of scope

Frontend controls (F7), trash for other resources (G8b), and changes to the adoption undo policy.
