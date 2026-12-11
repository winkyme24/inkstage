# Task 019 — `arrange` context fixes

> 中文摘要：`arrange` 上下文的三处修正（PR #47 架构师终审）。已定位置的"必须到达"节点和已定节点现在放在 SURROUNDINGS 的 `downstream` 键下，可它们并不都在碎片之后，这个标签会诱导模型把所有碎片都排到它们前面——改用 `placed` 键（仅 `arrange`），提示词不改。HERE 最多完整发送 200 个未定位置节点，其余只出现在脉络图里，引用它们的 move 仍然有效。完整发送的 20 个已定节点从整条脉络里均匀选取，而不是取最前面 20 个。没有迁移。

**Prerequisite:** Tasks 017 and 018 merged (they are). **No migration.** Read `docs/tasks/018-arrange.md` and the architect's final review on PR #47, then `app/services/assist/context.py` and `app/services/assist/arrange.py`.

**Review:** coordinator review only.

## Scope

1. **`placed` instead of `downstream` for `arrange`.** In the SURROUNDINGS material sent for `arrange`, the pinned and fixed placed nodes go under the key `placed`, not `downstream`. Other tools keep `downstream`. `arrange.md` and `_frame.md` are not changed (no version bump).
2. **Cap HERE at 200 unplaced nodes.** HERE holds at most 200 unplaced nodes in full, in list order (`unplaced_order`); the rest appear only in the outline map. The manifest still records every node, so a move that names an unplaced node outside HERE remains valid, at enqueue checks and at adoption.
3. **Spread the fixed nodes.** Every pinned placed node is sent in full as now. The up to 20 fixed (not pinned) placed nodes sent in full are chosen **evenly across the whole outline in tree order** — when there are more than 20, take the ones at evenly spaced indices (first and last included) — instead of the first 20.

## Tests required

- `arrange` SURROUNDINGS has `placed` and no `downstream`; another node tool still has `downstream`.
- 201 unplaced nodes: HERE holds the first 200 by `unplaced_order`; the 201st is in the map only; a scripted ordering that moves the 201st is accepted and adoptable.
- 60 fixed placed nodes: the 20 sent are spread across the outline (first and last included, roughly every third), not the first 20; pinned nodes all present.
- Existing `arrange` tests pass.

## Acceptance criteria

CI green on both databases. No migration, no prompt change.

## Out of scope

Anything else in `arrange` or the other tools.
