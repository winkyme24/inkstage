# Task 034 — Restore a deleted outline node

> 中文摘要：作者可查看项目脉络中手动删除的节点，并恢复一次删除涉及的整棵子树。此前单独删除的后代留在回收站。恢复优先使用原位置；原位置无法使用时，单个节点进入未定位区，有后代的子树移到顶层末尾，保留层级。

**Design:** B9 and G8a in the [frontend design](../design/frontend.md), sections 4.1, 4.8, 7 and 13. See also [Adoption records and undo](../design/adoption-undo.md).

**Review:** coordinator review only.

## Scope

1. Add `deleted=true` to the outline list. Return one entry per manual deletion with its descendants and deletion times, newest deletion first within the tree and unplaced lists. The body flag works as usual. The origin filter matches the deletion's root and includes its whole subtree. A descendant deleted with its parent can be recovered through the deletion's root.
2. Add `POST /api/projects/{project_id}/outline/nodes/{node_id}/restore`. Restore the deletion's root and descendants in one project-locked transaction. Previously deleted descendants stay in the trash. Each recovered node gets a new revision. Repeating the request returns 404 once the deletion has been restored.
3. Use the recorded parent and live sibling anchors when they still identify a place. When both anchors survive in their original order, insert after the earlier one. With one surviving anchor, restore next to it. An originally empty sibling group can be used when it is empty again. A missing or unplaced parent, ambiguous slot, or subtree that would exceed the depth limit triggers the fallback. An unplaced node returns to the end of the unplaced list. A placed leaf without a usable slot also goes there. A subtree goes to the end of the top-level tree because the unplaced list accepts only leaves.
4. Offer author-deleted adopted nodes. The new revision means a later undo treats restored content as the author's change and keeps it. Exclude nodes removed by undo so that manually restoring them cannot duplicate a subsequent adoption. Exclude gaps deleted by adoption so that undo remains responsible for putting them back. When a partial undo keeps the replacement in place, the gap and its content stay in the stored tombstone. If undo brings a gap back and the author then deletes it, offer that deletion as usual.
5. Support existing manual deletions using their shared timestamps and saved positions, since older rows have no deletion group or sibling anchors. Exclude existing tombstones identifiable as effects of recorded adoptions or undos. Deletions that predate adoption records have no separate provenance for replaced gaps.

## Tests required

- Cover nested and separate deletes, a parent deleted later, sibling placement, the depth fallback, repeated and concurrent restore, and missing entity references.
- Cover adopted nodes and replaced gaps before and after undo, including after the author deletes a gap returned by undo.
- Cover cross-owner and cross-project isolation and register the restore route in the route-completeness suite.
- Run Ruff lint and format checks, mypy, tests against SQLite and PostgreSQL, and the web checks. Regenerate and commit the OpenAPI contract and TypeScript types.

## Out of scope

Frontend controls (F7), trash for other resources (G8b), and changes to the adoption undo policy.
