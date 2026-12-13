# Task 018 — `arrange` and explicit order for unplaced nodes

> 中文摘要：第 5 步的第三个工具。`arrange` 给手里只有碎片的作者用：把"未定位置"的节点放进脉络里（相对已定位置的节点和必须到达的节点），每一处给出理由，并把放完后仍然空着的地方列成可采纳的空缺节点；放不进去的碎片不硬放，单独列出并说明原因；灵感池里用得上的条目也会被点出来（只提示，不自动建节点）；绝不改任何节点的内容。同时给 `outline_nodes` 加一个可为空的整数列，表示未定位置节点的顺序（只加列的迁移，留间隔，做法同 position），并去掉两处临时做法：采纳时的微秒时间差，和 bundle 导入时的排序 id。bundle 格式不变。提示词由架构师填写。依据 `docs/design/outline-and-assist.md` 第 4、6、13 节、第 16 节第 5 步，以及 backlog 中 Task 014 之后的决定。

**Prerequisite:** Tasks 013 and 014 merged (they are). Independent of Task 017 apart from the tool registry (whichever merges second rebases). **Read `docs/design/outline-and-assist.md` (§3, §4 `arrange`, §6, §13, §14), `docs/tasks/backlog.md` "Decisions after the Task 014 review", and `app/services/outline.py`, `app/services/bundle_import.py`, `app/services/assist/` first.**

**Review:** coordinator review, then architect final review (migration `0011`). The prompt in §4 is the architect's wording; use it unchanged.

> **Architect's decisions (2026-12-11):**
> 1. **Item shape — changed from the proposal.** An author with fragments often has few placed nodes or none, so a piece must be able to follow another piece placed in the same ordering, or a gap. An ordering is therefore one list of **moves applied in order**, each with a single reference ("comes directly after"), and no `before_id`:
>    `{title, moves: [...], leftover: [{node_id, reason}], ideas: [{idea_id, after_id, reason}], holds_because, costs}`
>    - a move that places a piece: `{node_id, parent_id, after_id, reason}`
>    - a move that names a gap: `{gap, title, purpose, parent_id, after_id}`, where `gap` is a key the model chooses (`g1`, `g2`, …), unique in the ordering
>    - `parent_id`: a placed node, or a piece placed by an earlier move, or null for the top level. `after_id`: a sibling under that parent — a placed node, a piece placed by an earlier move, or the key of an earlier gap — or null to come first.
>    - `leftover`: pieces the ordering does not place, with the reason. Not placing a piece is allowed; forcing one is worse.
>    - `ideas`: notes from the idea pool that belong near a place, with the reason. **Informational only**: nothing is created from them on adoption.
>    - No `flavour`, no surprise rule, 1–3 orderings.
> 2. **Staleness for the `{}` anchor** — as proposed, in the terms of the new shape. A piece named in `moves` that is no longer unplaced, is deleted, or has another `revision` → `assist.anchor_changed`. A placed node used as `parent_id` or `after_id` that has another `revision` or another place → `assist.outline_changed` with the list, adoptable with `accept_changes`; if it is gone, the body is invalid (`invalid_field` naming the move) and the author edits it out. Nodes added elsewhere, and pieces that became unplaced after the run, are not compared.
> 3. **All or nothing** — as proposed. The author edits the ordering in the adoption body. The server validates the edited list by the same rules as §2, so removing a move that later moves refer to is refused with the field named.
> 4. **Tier: `strong`, not `fast`.** Placing fragments with reasons is the whole value of this tool for an author who works from fragments; it is not a mechanical job.
> 5. **Idea pool.** The run sends the project's ideas that are neither discarded nor deleted, newest first, at most 100, each cut to 300 characters, as a block `IDEAS` (`id`, `text`, `tags`); the manifest records their ids. `_frame.md` names the block (bump its version). With `auto_context: false` the block is not sent.

## Scope

### 0. Explicit order for unplaced nodes (own commit, first)

The allocation and renumbering rule of this part is replaced by `docs/design/adoption-undo.md` section 3 ("A saved slot stays reserved").

- Migration `0011`: `outline_nodes.unplaced_order` — `BIGINT`, nullable, add-column only. CHECK: `unplaced_order IS NULL OR position IS NULL` (only unplaced nodes have it). Backfill existing unplaced nodes per project in their current listing order (newest first), with gaps of 2²⁰.
- Unplaced nodes are listed by `unplaced_order`, ties by `id`. Creating or unplacing a node appends it at the end (last + 2²⁰); placing a node clears it. Renumber the project's unplaced nodes in one transaction when a gap is exhausted (same rule as `position`). Inserting at a chosen point among unplaced nodes is not needed now.
- Remove the stopgaps: the microsecond `created_at` offsets in adoption (`_create_unplaced`) — nodes get consecutive `unplaced_order` in the given order instead; and the sorted `uuid4()` ids in bundle import — unplaced nodes are created in file order with `unplaced_order`. The bundle format does not change (file order is the order).
- `revision` is not changed by `unplaced_order` changes (as for renumbering).

### 1. Tool

| Code | Anchor | Input | Items | Role / tier | `max_tokens` |
| --- | --- | --- | --- | --- | --- |
| `arrange` | `{}` only | `{note? (≤ 2 000)}`; refused at enqueue when the project has no unplaced nodes (`assist_nothing_to_arrange`) | 1–3 `option` (orderings) | `assist` / `strong` | 12 000 |

Context: the map; in SURROUNDINGS, "here" holds **all unplaced nodes** in full, and the pinned and the fixed placed nodes are given in full beside them, within the existing caps; the `IDEAS` block (decision 5). The manifest records every node's revision and the idea ids.

### 2. Server checks on orderings

Moves are checked in order, against the manifest plus what earlier moves in the same ordering have done:
- `node_id` must be an unplaced node of the manifest, named at most once across `moves` and `leftover`;
- `parent_id` must be a placed node of the manifest or a piece placed by an earlier move (never a gap), or null; `after_id` must be a child of that parent at that point — a placed node, a piece placed earlier, or an earlier gap's key — or null;
- gap keys are unique; the resulting tree respects depth ≤ 4; a placed node is never moved.
- An invalid move drops the whole ordering (`partial`). `leftover` and `ideas` entries with unknown ids are removed without dropping the ordering.
- **No content change:** a piece's move carries ids and a reason only; the model has no field for a piece's title, body or purpose (`extra="forbid"`). A gap has `title` and `purpose` and no body.

### 3. Adoption

Extends Task 012 for `arrange` (one write transaction under the project lock): the moves are applied in the order given: a piece is moved to its place through the outline store (its `revision` +1, as for any move); a gap is created there as an `open` node with its title and purpose and `origin_item_id`. `leftover` and `ideas` cause no write. Staleness per decision 2; all or nothing per decision 3. The 500-node cap counts all moves.

### 4. Prompt (architect's wording)

`server/app/prompts/arrange.md`, `version: 1`, after `_frame.md`:
```
The author has pieces of this story that are not yet in the outline. OUTLINE lists them under
"unplaced"; in SURROUNDINGS, "here" gives each of them in full. Part of the outline may already
be in place. Pinned nodes are scenes the story must reach.
IDEAS holds loose notes from the author's idea pool.
AUTHOR TEXT may say what the author is unsure of.

Propose one to three orderings. An ordering says where each piece goes and what is still
missing once the pieces are there.
- Do not change a piece. You place it; you do not retitle, rewrite, merge or split it.
- Do not move a node that is already placed.
- Place each piece by what it needs. A consequence goes after its cause. A piece in which
  someone knows something goes after the piece in which they learn it. A piece of great
  force needs something before it that makes the reader care.
- The order of telling may differ from the order of events when holding something back makes
  a later piece land harder. When you do this, say so in the reason.
- Pinned nodes are destinations. Place the pieces so that the story can still reach each one.
- Give a reason for every piece: what must already have happened, and what the piece makes
  possible afterwards. "It fits here" is not a reason.
- Where two neighbours cannot follow one another without something between them, name the
  gap: a short title for what is missing, and in purpose what it has to accomplish. Do not
  fill it. A gap is a question for the author, not an invention of yours.
- If a piece does not belong anywhere yet, do not force it. List it in leftover and say why.
- If a note in IDEAS would fill a gap or belongs beside a piece, list it in ideas with the
  place and the reason. Do not turn it into a node.
One ordering is enough when the pieces allow only one. If you give more, they must differ in
shape, such as events in order against opening late and reaching back, or a different thread
leading. Two orderings that differ by swapping neighbours are one ordering.
In holds_because say why a reader can follow the story in this order. In costs say what this
order gives up, for example a secret that comes out earlier than it might.

Write moves in the order they are to be applied. Each move puts one thing directly after
another under a parent:
- parent_id: the node it goes under, or null for the top level.
- after_id: the sibling it comes directly after, or null to come first under that parent.
Both may name a node already placed, or a piece placed by an earlier move in the same list.
after_id may also name an earlier gap by its key.
```
Output format, appended: `Return only a JSON object with an items array of one to three elements. Each has kind "option" and content holding title; moves, an array in which each element is either {node_id, parent_id, after_id, reason} for a piece or {gap, title, purpose, parent_id, after_id} for a gap, where gap is a key such as "g1"; leftover, an array of {node_id, reason}; ideas, an array of {idea_id, after_id, reason}; and string holds_because and costs fields.`

## Tests required

Fake adapter, both engines:
- §0: migration backfill keeps the current order; create / unplace append; place clears; renumbering on exhaustion; CHECK rejects `unplaced_order` on a placed node; adoption of `enrich_cast` with `{}` keeps the given order without timestamp offsets; bundle import keeps file order; downgrade.
- `arrange`: refused with no unplaced nodes; valid orderings stored; a piece placed after a piece from an earlier move, after a gap, and under a piece from an earlier move; an invalid move (unknown id, a placed node as `node_id`, a piece named twice, a reference to a later move, a gap as parent, over depth) drops the ordering → `partial`; unknown ids in `leftover` and `ideas` removed; extra content fields rejected; `IDEAS` sent (not discarded, not deleted, capped, cut to 300 characters), recorded in the manifest, and absent with `auto_context: false`; the prompt file's text equals §4; the frame's new version is in the manifest.
- Adoption: pieces land where placed, in order, revisions +1; gaps created as `open` with origin; `leftover` pieces stay unplaced; no node is created from `ideas`; an edited body with a move removed that later moves refer to is refused; refused when a piece is no longer unplaced or changed; a changed reference node → list and `accept_changes`; a missing one → `invalid_field`; all or nothing; no piece's title, body or purpose differs afterwards.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

An author with fragments can get 1–3 orderings with reasons, the gaps that remain, the pieces left out and the ideas worth a look, and adopt one. Unplaced nodes keep an explicit order everywhere. Migration `0011` runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Inserting an unplaced node at a chosen point among the unplaced ones; `stress_test` / `flesh_out` (Task 017); the frontend.
