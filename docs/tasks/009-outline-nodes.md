# Task 009 — Outline nodes

> 中文摘要：脉络节点。作者的故事脉络是一棵有顺序、可分层（最多 4 层）的节点树：每个节点写"发生了什么、为什么在这里"，标明已定 / 意向 / 空缺，可以钉成"必须到达"，也可以暂时"未定位置"。本任务只做表和接口：树的读取、增改删、移动、批量创建。不调用模型，不做求助记录，不做界面。依据 `docs/design/outline-and-assist.md` D1、第 3 节和第 16 节第 1 步。

**Prerequisite:** Tasks 006 and 007 merged (project-child helper, `project_writer()`, lock-aware stores). Runs in parallel with Task 008 (no migration there). Task 010 builds on this task. **Read `AGENTS.md` (rules 3, 9), `docs/design/outline-and-assist.md` (D1, D2, §3, §14 "Outline"), and the Task 006/007 code (`app/services/entities.py`, `app/services/ideas.py`, `app/services/projects.py`) first.**

**Review:** adds an owned table → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

The author's plan for the story is stored as a tree the tools can point at: ordered, nestable, with each node saying how settled it is. Every later outline tool (design §4) reads and writes this table.

## Scope

### 1. `outline_nodes` (project child, soft-deleted)

| Field | Notes |
| --- | --- |
| id, owner_id, project_id, created_at, updated_at, deleted_at | `ProjectChildMixin`; `__table_args__` start with `*project_child_constraints("outline_nodes")`. Also `UNIQUE (id, owner_id, project_id)` (target of the parent key) |
| parent_id | Nullable. Composite foreign key `(parent_id, owner_id, project_id) → outline_nodes (id, owner_id, project_id)`, so a parent is always in the same project and owner |
| position | `BIGINT`, nullable. Order among siblings. **Null means unplaced** |
| title | 1–200 characters |
| body | Optional, up to 4 000 characters |
| purpose | Optional, up to 1 000 characters |
| state | `fixed` / `rough` / `open` (CHECK constraint). Default `rough` |
| pinned | bool, default false |
| entity_ids | JSON list of entity ids, 0–30, unique |
| origin_item_id | Nullable UUID, **no foreign key yet**: `assist_items` does not exist. Task "design step 3" adds the key. Not accepted from clients in this task (always null) |

Index: `(project_id, parent_id, position)`.

Invariants (enforced in the service, inside the project lock; tested):
- **Unplaced nodes have no parent and no children**: `position IS NULL` ⇒ `parent_id IS NULL` (also a CHECK constraint), and nothing may be created or moved under an unplaced node.
- **Depth at most 4.** A root is level 1. A create or move that would put any node of the moved subtree below level 4 is refused (`validation_failed`, type `outline_too_deep`).
- **No cycles.** Moving a node under itself or one of its descendants is refused (`validation_failed`, type `outline_cycle`), with a parent-chain walk like the place check in Task 006, inside the project lock.
- A parent must be a live node of the same project (a missing, deleted or foreign parent is a field error `reference_missing`, as in Task 006 — not 404 on the route).

### 2. Ordering

- Positions are allocated with gaps of **2²⁰** (design: as scene positions in the story-layer design). Appending takes the last sibling + 2²⁰; inserting between two siblings takes the midpoint.
- When there is no integer between the neighbours, **renumber that sibling group** (2²⁰, 2·2²⁰, …) in the same write transaction, then insert. Renumbering touches only that group's `position` and `updated_at`.
- Siblings are ordered by `position`, ties by `id`.
- Placing a node: `after_id` or `before_id` (a sibling under the target parent), or neither (append at the end).

### 3. `entity_ids`

A JSON reference list (`AGENTS.md` rule 3). On write, ids **newly introduced** compared with the stored list are validated through the entity repository of the same project: live entity of any kind, else field error `reference_missing` (same indistinguishable error as Task 006). Ids already stored pass through. On read, each id is resolved through the repository and returned as `{id, name, kind}` or `{id, missing: true}`. Resolve per request in one query for all nodes returned, not one query per node.

### 4. Store

`OutlineStore` in `app/services/outline.py`, built like `IdeaStore`: reads through `for_project()`, writes only through an `outline_writer()` built on `project_writer()`, and every write method calls the lock check. Do **not** introduce a third way of declaring the lock; the backlog item "lock object from `project_writer()`" is for a later task.

### 5. Endpoints (under `/api/projects/{project_id}/outline`)

- `GET /nodes` — the whole live tree: `{"tree": [...nested...], "unplaced": [...]}`. Each node: id, parent_id, position, title, state, pinned, entity references, created_at, updated_at, children. `body` and `purpose` only with `?bodies=true`. Unplaced nodes newest first.
- `POST /nodes` — `{title, body?, purpose?, state?, pinned?, entity_ids?, parent_id?, after_id?, before_id?, unplaced?}`. `unplaced: true` excludes the placement fields.
- `GET /nodes/{node_id}` — one node with body and purpose.
- `PATCH /nodes/{node_id}` — `title`, `body`, `purpose`, `state`, `pinned`, `entity_ids`. Placement changes only through `move`. Explicit `null` clears `body` / `purpose`; `null` for the others is a validation error.
- `DELETE /nodes/{node_id}` — soft-deletes the node **and its whole subtree** in one transaction (same `deleted_at`). Answers 404 afterwards for each of them.
- `POST /nodes/{node_id}/move` — `{parent_id, after_id | before_id}` (parent_id null = root level) or `{unplace: true}`. Unplacing a node that has children is refused (`validation_failed`, type `outline_has_children`): the author moves or deletes the children first.
- `POST /nodes/bulk` — `{parent_id?, after_id?, before_id?, nodes: [...]}`: up to 200 nodes, each with the create fields and an optional `children` list (nesting limited by depth), created in order at one place in **one** transaction; all or nothing. Returns the created subtree. Used later by import and adoption.

### 6. Text fields

Task 008 introduces one shared text type for user-entered strings. If Task 008 is merged when you start, use it for `title`, `body` and `purpose`. If not, reject `\x00` the way Task 006 does; Task 008 (or a follow-up) converts these fields with the rest. Say which in the PR.

## Tests required

Design §14 "Outline", on both engines:
- Tree operations: create at root, as child, after/before a sibling, append; nested read with and without bodies; unplaced list.
- Ordering with gaps; midpoint insert; exhausting a gap triggers renumbering of that sibling group only, in one transaction, with order preserved.
- Unplaced: created without parent; cannot have children; move in and out; unplacing a node with children refused; CHECK constraint rejects a direct insert of an unplaced node with a parent.
- Move: within a parent, to another parent, to root; refused under itself or a descendant (cycle); refused when the subtree would exceed depth 4; depth 4 itself allowed.
- Subtree soft delete: all descendants gone from the tree and answer 404; siblings untouched.
- `entity_ids`: valid ids accepted; another project's, another user's, a deleted or missing entity refused with the same field error; an entity deleted after write reads as missing and survives an unrelated PATCH; more than 30 or duplicates refused.
- Bulk: nested create in order; one invalid node rolls back all; over 200 refused; depth enforced across the bulk.
- `origin_item_id` cannot be set through the API.
- Lock: `OutlineStore` refuses writes when not built by the writer.
- Isolation: `outline_nodes` registered as a nested resource; every route covered by route completeness (`move` and `bulk` included); another user's project or node → 404; nodes of a deleted project → 404.
- Composite keys: direct inserts with a mismatched owner, or a parent in another project, are rejected by the database on both engines; the Task 006 metadata test covers the table.
- No node text in logs at DEBUG.
- Locale keys for every new error code in both languages.

## Acceptance criteria

- An author can build, reorder, nest, pin, park (unplace) and delete outline nodes through the API; another user sees none of it.
- Migration `0009` (after `0008`) runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Any model call, assist runs and items, adoption, `origin_item_id` logic beyond the nullable column, import and export (Task 010), node revision history, the frontend.
