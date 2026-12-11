# Task 018 — `arrange` and explicit order for unplaced nodes

> 中文摘要：第 5 步的第三个工具。`arrange` 给手里只有碎片的作者用：把"未定位置"的节点放进脉络里（相对已定位置的节点和必须到达的节点），每一处给出理由，并把放完后仍然空着的地方列成可采纳的空缺节点；绝不改任何节点的内容。同时给 `outline_nodes` 加一个可为空的整数列，表示未定位置节点的顺序（只加列的迁移，留间隔，做法同 position），并去掉两处临时做法：采纳时的微秒时间差，和 bundle 导入时的排序 id。bundle 格式不变。提示词由架构师填写。依据 `docs/design/outline-and-assist.md` 第 4、6、13 节、第 16 节第 5 步，以及 backlog 中 Task 014 之后的决定。

**Prerequisite:** Tasks 013 and 014 merged (they are). Independent of Task 017 apart from the tool registry (whichever merges second rebases). **Read `docs/design/outline-and-assist.md` (§3, §4 `arrange`, §6, §13, §14), `docs/tasks/backlog.md` "Decisions after the Task 014 review", and `app/services/outline.py`, `app/services/bundle_import.py`, `app/services/assist/` first.**

**Review:** coordinator review, then architect final review (migration); the architect writes and reviews the prompt.

> **Prompt: the architect writes the wording into §4 before dispatch.** Until then this task is not dispatched.
>
> **Architect to confirm** (coordinator's proposed reading in brackets):
> 1. Item shape. [An ordering is an `option` whose content is `{title, flavour, placements: [{node_id, parent_id, after_id, before_id, reason}], gaps: [{title, purpose, parent_id, after_id, before_id}], holds_because, costs}`; the other D3 fields are not required for `arrange`. 1–3 orderings; no surprise rule.]
> 2. Staleness for `{}` anchor. [Adoption is refused (`assist.anchor_changed`) if any node named in `placements` is no longer unplaced, is deleted, or has a different `revision`. The placed nodes used as reference points (`parent_id`, `after_id`, `before_id`) are the surroundings: changed or gone → `assist.outline_changed` with the list, adoptable with `accept_changes` when the place still exists; a reference node that is gone makes that placement impossible → refused.]
> 3. Partial adoption. [All or nothing: the author edits the ordering in the adoption body (drop placements they do not want, move a gap) rather than adopting part of it.]

## Scope

### 0. Explicit order for unplaced nodes (own commit, first)

- Migration `0011`: `outline_nodes.unplaced_order` — `BIGINT`, nullable, add-column only. CHECK: `unplaced_order IS NULL OR position IS NULL` (only unplaced nodes have it). Backfill existing unplaced nodes per project in their current listing order (newest first), with gaps of 2²⁰.
- Unplaced nodes are listed by `unplaced_order`, ties by `id`. Creating or unplacing a node appends it at the end (last + 2²⁰); placing a node clears it. Renumber the project's unplaced nodes in one transaction when a gap is exhausted (same rule as `position`). Inserting at a chosen point among unplaced nodes is not needed now.
- Remove the stopgaps: the microsecond `created_at` offsets in adoption (`_create_unplaced`) — nodes get consecutive `unplaced_order` in the given order instead; and the sorted `uuid4()` ids in bundle import — unplaced nodes are created in file order with `unplaced_order`. The bundle format does not change (file order is the order).
- `revision` is not changed by `unplaced_order` changes (as for renumbering).

### 1. Tool

| Code | Anchor | Input | Items | Role / tier | `max_tokens` |
| --- | --- | --- | --- | --- | --- |
| `arrange` | `{}` only | `{note? (≤ 2 000)}`; refused at enqueue when the project has no unplaced nodes (`assist_nothing_to_arrange`) | 1–3 `option` (orderings) | `assist` / `fast` | 12 000 |

Context: the map (with unplaced nodes and their numbers), the bodies and purposes of **all unplaced nodes** and of the pinned nodes, within the existing caps; manifest records every node's revision.

### 2. Server checks on orderings

- Every `node_id` in `placements` must be an unplaced node of the manifest; each at most once; reference ids must be placed nodes of the manifest (or null for the root level); the resulting tree must respect depth ≤ 4 and have no cycles. An invalid placement drops the whole ordering (`partial`).
- **No content change:** orderings carry ids and reasons only; any field that would change a node's title, body or purpose is not part of the model and is rejected by `extra="forbid"`.
- Gaps become `open` nodes on adoption.

### 3. Adoption

Extends Task 012 for `arrange` (one write transaction under the project lock): each placed node is moved to its place through the outline store (its `revision` +1, as for any move), in the order given; gaps are created as `open` nodes with `origin_item_id`; staleness per confirmation 2; all or nothing per confirmation 3. The 500-node cap counts placements plus gaps.

### 4. Prompt (architect's wording)

`server/app/prompts/arrange.md`, `version: 1`, after `_frame.md`, followed by the JSON output format:
```
(architect to write)
```

## Tests required

Fake adapter, both engines:
- §0: migration backfill keeps the current order; create / unplace append; place clears; renumbering on exhaustion; CHECK rejects `unplaced_order` on a placed node; adoption of `enrich_cast` with `{}` keeps the given order without timestamp offsets; bundle import keeps file order; downgrade.
- `arrange`: refused with no unplaced nodes; valid orderings stored; invalid placement (unknown id, placed node, twice, over depth, cycle) drops the ordering → `partial`; extra content fields rejected.
- Adoption: nodes land where placed, in order, revisions +1; gaps created as `open` with origin; refused when a placed node is no longer unplaced or changed; surroundings change → list and `accept_changes`; all or nothing.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

An author with fragments can get 1–3 orderings with reasons and remaining gaps, and adopt one. Unplaced nodes keep an explicit order everywhere. Migration `0011` runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Inserting an unplaced node at a chosen point among the unplaced ones; `stress_test` / `flesh_out` (Task 017); the frontend.
