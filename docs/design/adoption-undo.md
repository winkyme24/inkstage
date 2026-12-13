# Adoption records and undo — design

> 中文摘要：作者把 AI 的方案"采纳"进脉络之后，要能看到采纳过什么，也要能一键撤回。做法是**每次采纳单独记一笔**，记下这次采纳做了哪几件事以及怎样反着做回去：新建了哪些节点和人物卡、把哪个节点改成了"已定"、顶掉了哪个空位、把哪些片段摆到了什么位置。这一笔只记编号和状态，**不存任何正文**。
>
> **撤销的规则：**
> - 作者没动过的部分原样撤回：新建的节点和卡片移除，被顶掉的空位放回原处，节点的"已定"改回原来的状态，摆好的片段放回"未定位置"。
> - **作者采纳之后自己改过的东西，撤销绝不删除。** 遇到这种情况先告诉作者哪些被改过，作者确认后只撤没动过的部分，改过的留下。留下的节点还在用的人物卡也一并留下。
> - 两次采纳叠在一起时（后一次建在前一次的结果上），先撤后一次、再撤前一次，脉络会完全回到原样。反过来先撤前一次，系统会先提醒，并建议先撤后一次。
> - 撤销之后可以再次采纳同一个方案，也可以改选同一次求助里的另一个方案，不用重新花钱跑一遍。
> - 删除一次求助的内容不影响已经采纳的东西，也不影响撤销。导出的项目文件不带采纳记录，导入后的新项目没有可撤销的历史。
>
> **顺带修正一个缺陷：**现在客户端可以把方案标成"已选"，而排顺序（`arrange`）的采纳把"已选"当成"已经采纳"，结果一个只是被标记过的方案再也采纳不了。改为：是否采纳过只看有没有采纳记录，"已选"只是作者的标记。
>
> 分三步做，每步一个 PR：先记账，再撤销，最后补上"撤销后再次采纳"所需的版本号处理。

Status: **proposed**; approved when this PR is merged. Author: architect. Nothing here is implemented; tasks are cut from section 10 once it is merged. `scene-workbench.md` section 8 says what adoption and undo learn about scenes.

All examples are invented (`AGENTS.md` rule 1).

This design amends `outline-and-assist.md` sections 3, 6, 7 and 8, and closes the item "Follow-ups from the Task 013 review" in `docs/tasks/backlog.md`.

## 1. What this is for

Adoption is the one place where a model's proposal becomes part of the author's story. Today it can be reversed only by hand: find the nodes that carry the item's `origin_item_id` and delete them. That leaves four things behind:

- an anchor that the adoption changed from `open` or `rough` to `fixed` (`fix_anchor`);
- an `open` gap that the adoption replaced (it is deleted, and nothing brings it back);
- cards that the adoption created;
- for `arrange`, every piece that was moved: moved pieces carry no `origin_item_id`, so nothing records which adoption placed them.

An author who cannot take a step back will hesitate to take it. The author must be able to see what was adopted and undo it as one act, without losing anything they wrote afterwards.

In scope: a record of every adoption; undo; adopting again after an undo; the `picked` fix in section 7.

Out of scope: undo of the author's own edits (cards have revision history; outline nodes do not, see the rejected options below); redo; trash and restore of single nodes; the screens.

## 2. Decisions

### D1. One record per adoption, holding how to reverse it
Every adoption writes one row, in the same transaction, that lists what the adoption did and the values needed to reverse each step. Undo reads that row, live rows and other adoption records as described in section 4.

Rejected, with reasons:
- **A general change log of every outline write.** It would give undo for everything, but it is a second history mechanism beside revisions, it stores the author's text a second time, every future writer must remember to feed it, and replaying it across concurrent edits is a merge problem. Too much machinery for the need.
- **Revision history per node, and undo as "restore each node".** An adoption is a change to a group: new nodes, a removed gap, an anchor, moved pieces, cards. Restoring nodes one at a time cannot say which changes belong together, and cannot remove a node that did not exist before.

### D2. The record holds no text
Reversing an adoption needs identifiers, a previous state, previous revision numbers and a previous order value. It never needs the author's words: created nodes and cards still exist, and a replaced gap is soft-deleted, so its row is still there. The record therefore stores no title, body, purpose, card content or option text. This is what keeps erasure and export simple (section 6).

### D3. Undo never deletes what the author changed afterwards
Each thing the adoption created or changed is compared with the state the adoption left it in. What is untouched is reversed. What the author has since edited, moved, built on or referred to is left in place, and so is anything that content left in place still uses. If anything has to be left, the author is told what and must confirm before a partial undo happens (section 4).

### D4. "Adopted" means an active record; `picked` is only the author's mark
Whether an item has been adopted is decided by the record, not by the item's `state` and not by looking for nodes (section 7).

## 3. What is recorded

### `assist_adoptions` (project child)
| Field | Notes |
| --- | --- |
| item_id | → `assist_items (id, owner_id, project_id)` |
| tool | The run's tool code, copied so that the list reads without the run |
| effects | JSON, validated by a versioned model (`schema_version`); see below. Identifiers, states and integers only |
| undone_at | Nullable. Null means the adoption is **active** |
| undo_report | Nullable JSON: what the undo reversed and what it left (section 4). Identifiers and reason codes only |
| updated_at | |

- At most one active adoption per item. Adoption and undo both run under the project lock, which is what enforces it; a partial unique index on `(item_id)` where `undone_at` is null backs it up on both databases. The task gives the index predicate for each dialect.
- The table is not append-only: `undone_at` and `undo_report` are set once. `effects` is written when the adoption is made and never changed afterwards, by anything. Rows are never deleted.
- Identifiers inside `effects` have no foreign keys. They are resolved through the stores when an undo reads them, and a target that is missing or deleted reads as gone (`AGENTS.md` rule 3). There is one stated exception: the replaced gap is always soft-deleted, and the undo reads that deleted row, through the owner-scoped repository, in order to bring it back.

### Effects, for every adopting tool
An adoption is a fixed sequence of at most five kinds of step. The record keeps one entry per step that actually happened.

| Step | Happens in | Recorded | Reversed by |
| --- | --- | --- | --- |
| **Nodes created** | every tool; for `arrange`, the `open` nodes it creates for gaps | each node id, in creation order, with its revision | soft-deleting the node |
| **Cards created** | `enrich_cast`, and any option that proposes cards | each entity id with its revision | soft-deleting the card |
| **Anchor fix asked for** (`fix_anchor`) | `justify`, `flesh_out`, `ground_emotion`, `free_question` on a node | node id; whether this adoption changed the state; if it did, `state_before` (`open` or `rough`) and the revision before and after | setting the state back, once no other active adoption asked for the same (section 4) |
| **Open gap replaced** | every tool except `justify`, `flesh_out` and `ground_emotion`, when the anchor is a single unpinned `open` leaf and `fix_anchor` is not set | node id, its parent, and the live siblings just before and just after it, read **before** the adoption creates its own nodes (they are inserted directly before the gap and must not be recorded as its neighbour) | bringing the same row back (section 4) |
| **Pieces placed** | `arrange` | per moved node, in the order applied: node id, revision before and after, `unplaced_order` before | making the node unplaced again |

**A saved slot stays reserved.** While an adoption is active, the `unplaced_order` saved for each piece it placed counts as in use. A node that is created unplaced or becomes unplaced gets the next number after the highest in use, counting both the live unplaced nodes and these saved numbers. A saved number is therefore never given to another node, and no record ever needs correcting. The unplaced list is never renumbered: the range allows about 8 × 10¹² appends per project, and a request that would exceed it fails. This replaces the renumbering rule in Task 018, part 0.

- An anchor that was already `fixed` is not changed by the adoption. The request is still recorded, with "changed: no", so that undoing an earlier adoption on the same anchor does not take the `fixed` state away from under this one.
- Version 2 effects add the recorded parent and position for created nodes and placed pieces to distinguish moves from edits. An already-fixed anchor also records the revision observed at adoption. Version 1 effects remain readable. A revision mismatch without location metadata and an anchor with no usable revision are reported as `edited`.
- Every "revision before" in a record is the node's **effective** revision (section 5), from build step 3 on.
- An `arrange` ordering adopted with no moves writes a record with no effects. It still marks the item as adopted and can be undone.
- `import_outline` and `enrich_cast` at the whole outline create nodes and nothing else (plus one card for `enrich_cast`).
- Renumbering of sibling positions during an adoption is not an effect: it changes no revision and needs no reversal.
- **Every adopting path writes a record.** A tool added later (for example `guide` proposals that set the theme line or a tag) adds its own effect kind in the same task. A test enumerates the tools that can adopt and fails if one of them writes without a record.

Adoptions made before this table exists have no record, and cannot be undone through the endpoint. No backfill is attempted, because the old data cannot say what an adoption changed. For them the old rule stays: an item with **no record at all**, active or undone, counts as adopted while live nodes carry its `origin_item_id`. The rule is not applied to an item that has a record, or the nodes kept by a partial undo would block adopting it again. One older case is not covered by it: an `arrange` ordering that only moved pieces left no node with its `origin_item_id`, so after step 1 it reads as merely marked. That is safe: the moved pieces are placed and have newer revisions, so adopting it again answers `assist.anchor_changed`.

## 4. Undo

One write transaction under the project lock. It either completes or changes nothing.

### Classifying each effect
Nodes are decided first, then cards, because whether a card is still in use depends on which nodes stay.

| Thing | **Untouched** when | Otherwise |
| --- | --- | --- |
| Created node | its revision is the recorded one, and every live descendant is a node created by this adoption that is itself untouched | **changed**: edited, moved, carrying nodes from elsewhere (`has_children`), or **`replaced`** (below); **gone** if deleted in any other way |
| Created card | its revision is the recorded one, and no node or card that survives this undo refers to it. This includes the adoption's own kept nodes and replaced nodes that could return in a later undo | **gone** if already deleted; else **changed** (`edited` or `referenced`) |
| Fixed anchor | its revision is the recorded "after" value | **gone** if deleted; else **changed** |
| Placed piece | its revision is the recorded "after" value, and it has no live children once the rest of this undo is applied | **gone** if deleted; else **changed** |

**`replaced`.** A created node may be `open`, and a later adoption may have replaced it: that node is then soft-deleted and named as the replaced gap in the later adoption's record. Such a node is not gone. While it has not been brought back it is **changed**, with the reason `replaced` and the id of the adoption that replaced it. This holds whether that later adoption is still active or was undone in part and kept nodes in the place. The undo finds it by looking, for each deleted created node, for a record of the project that names it as its replaced gap.

**References from tables added later.** The "untouched" tests above name the references that exist today: outline nodes and cards. A task that adds a new kind of reference to an outline node or an entity (a scene's link to a node, a scene's cast) extends these tests in the same PR: a created node or card that such a row refers to is `changed` (`referenced`).

### Stacked adoptions
A node created by a later adoption counts as "from elsewhere", the same as one the author added by hand. There are two ways a later adoption can build on an earlier one, and the result of undoing both depends on the order only in the second.

**The later one added children** (for example `flesh_out` on a node that a `bridge` created). Earlier first: the shared node is `changed` (`has_children`), the author gets the 409, and with `keep_edited` that node stays; undoing the later one afterwards removes the children and leaves the node as kept content. Later first: the children go, the node is untouched again, and the earlier undo is complete. From build step 3 this also holds when the later adoption fixed that node as its anchor; before step 3, undoing that later adoption gives the node a new revision and the earlier undo reports it as `edited` (section 5).

**The later one replaced an `open` node of the earlier one.** Example: adoption 1 (`bridge`) replaces the author's gap G with a node N1 and an `open` node N2; adoption 2 bridges at N2 and replaces it with M1.

| Order | What happens | Outline afterwards |
| --- | --- | --- |
| Later first: undo 2, then undo 1 | Undo 2 removes M1 and brings N2 back with its id and revision. Undo 1 then finds N1 and N2 untouched, removes both and brings G back. Both are complete. | Exactly as before adoption 1: G in its place |
| Earlier first: undo 1, then undo 2 | Undo 1 answers `409`: N2 is `replaced` by adoption 2. With `keep_edited` it removes N1, leaves N2 as it is, and does **not** bring G back, because the place is still filled. Undo 2 later removes M1 and brings N2 back. | N2, an `open` node, where G was; G stays deleted. The author was told at the 409 |

The same holds for `arrange` followed by `bridge` on one of the gaps that `arrange` created: later first restores everything; earlier first answers the 409 for the replaced gap, and after both undos that gap node remains as an ordinary `open` node.

So there is one ordering rule, and it is advice, not a refusal: **undo the later adoption first.** The 409 carries the id of the adoption that replaced the node, so the client can offer exactly that.

**Two adoptions replaced neighbouring gaps.** This is not a dependency: neither adoption changed anything the other created, so neither undo answers the 409 and the order does not matter. Each gap records the other place as a neighbour, in whatever form it had at the time, and the stand-in rule above finds that place again. Example: siblings G1, G2, R; adoption 1 replaces G1 with N1, adoption 2 replaces G2 with N2. Undo 1 first puts G1 before N2; undo 2 first puts G2 after N1; after both, in either order, the outline is G1, G2, R with both revisions unchanged.

**A recorded neighbour came from an adoption that replaced no gap** (a bridge's node, a piece placed by `arrange`) **and that adoption was undone first.** Nothing stands in for such a node. The gap then returns by its old position (place 5): in the right place unless the siblings were renumbered in between, and reported as `restored_elsewhere` either way.

### What undo does
1. **Created nodes** that are untouched are soft-deleted. A changed node stays, and so do its ancestors. A `replaced` node is left as it is, deleted, for the adoption that replaced it to bring back.
2. **Created cards** are decided after the nodes. An untouched card is soft-deleted. A changed card stays; in particular a card that a kept node of this adoption still refers to stays.
3. **Placed pieces** are handled in reverse order of application, so that a piece placed under another piece is dealt with first. An untouched piece becomes unplaced again with its saved number, which is free by the rule in section 3; it is then exactly where it was among the pieces that were there, and before every piece added since. A changed piece stays where the author has it.

   Data written before that rule may hold an unplaced node that reused the saved number. The returning piece was there first: it keeps the number, and only the node that reused it moves, to a free number above it and below the next number in use. If there is no free number, if two returning pieces hold the same number, or if the record holds no number, the returning piece goes to the end of the unplaced list instead. Such a piece is listed in `unplaced_elsewhere_node_ids`, gets a new revision without equivalence, and the undo is not complete. Other nodes' numbers are never changed to make room.
4. **The place itself** — the anchor's state and the replaced gap — is restored only when the undo is **complete for nodes**: every created node is now removed or was already gone. A `replaced` node is neither. If any node of the adoption is kept, the place stays as the adoption left it, because something still fills it.
   - **The anchor.** While another active adoption has a recorded `fix_anchor` request on the same node, the anchor keeps its state and the report says `shared`. When the last active adoption with such a request is undone, the state goes back to the `state_before` held by the record that changed it, provided the anchor is untouched since that change. An undone record can pass on its `state_before` only when its report says `shared`. A `kept` decision in that sequence takes precedence over a shared request because a partial undo deliberately left the anchor fixed.
   - **The gap** comes back as the same row with the same id. Its place is the first of these that applies:
     1. after its recorded earlier sibling, if that node is a live child of the recorded parent;
     2. before its recorded later sibling, on the same condition;
     3. after the stand-in for its recorded earlier sibling;
     4. before the stand-in for its recorded later sibling;
     5. by its old position: before the first live child of the recorded parent whose `position` is greater than the one the gap's deleted row holds, in the present order; after all of them if none is greater;
     6. as the last child of the recorded parent, if the deleted row holds no position.

     If the parent is gone, unplaced or at the depth limit, the gap comes back unplaced.

     **Stand-ins.** A recorded neighbour that is not a live child of the recorded parent may have been taken out by an adoption or by an undo, and what took its place stands in for it:
     - If a record of the project names the neighbour as its replaced gap, the nodes that adoption created that are live children of the recorded parent stand in, except one its own record shows as `moved`. When several records name it, the newest that yields a stand-in is used.
     - If the neighbour is a node an adoption created and that adoption replaced a gap, that gap stands in when it is a live child of the recorded parent.

     A candidate that is itself not a live child is followed in the same two ways, each node at most once, so a chain of replacements and undos is followed to its end. Of several stand-ins, the last in the present order stands for an earlier sibling and the first for a later sibling. It does not matter whether the other adoption is active or undone.

     **Recorded place.** Places 1 to 4 are the gap's recorded place, and so is any place when the parent has no other live child. The gap then keeps its revision and the report says `restored`. Places 5 and 6 among other children are a best guess: the report says `restored_elsewhere`, the gap gets a new revision like any moved node, and the undo is not complete. The same holds when the gap comes back unplaced, and when both neighbours were found (as they are or through stand-ins) but the earlier one now stands after the later one.

     **Why place 5 is only a guess.** Positions are not identities. Renumbering the siblings rewrites the live rows and leaves a deleted row's number as it was, and nothing records that it happened, so after a renumbering the old number may point to a different place. Undo cannot tell, so it never reports this place as exact.
5. The record gets `undone_at` and its report; the item's `state` goes back to `open`. Stored undo reports carry `schema_version: 2` when writing the unplaced fallback list. A version 1 report, including a report without a version, reads with an empty list.

### When something was changed
The first request carries no flag. If any effect is **changed**, nothing is done and the answer is `409 assist.adoption_edited`, whose `params` list everything that would be kept — nodes and cards — by kind and reason, with the replacing adoption's id for `replaced`. The preview of section 8 lists the same. The author then repeats the request with `keep_edited: true`: the untouched parts are reversed and the changed ones are kept. Kept nodes and cards are ordinary content from then on; they keep their `origin_item_id` as a note of where they came from.

There is no option to remove changed content through undo. The author deletes it by hand if that is what they want. An undo that can destroy the author's later work would defeat its purpose.

If every effect is gone, the undo succeeds and only closes the record.

### Not offered
- **Redo.** Adopt again instead (section 5).
- **A time limit.** A record can be undone as long as it is active.
- **Undo for an adoption without a record** (made before this table).

## 5. Adopting again after an undo

After an undo the item, and every other item of the same run, should be adoptable again without running the tool a second time. Trying one ordering from `arrange`, taking it back and trying the next is the normal way to use that tool.

What already works once the undo has run: the created nodes are gone, so a span has its earlier members again; a replaced gap is back with the same id and revision, so the anchor check sees the node it saw when the run started.

What does not work without more: an undo that sets an anchor back from `fixed`, or makes a piece unplaced again, is a change to that node and gives it a new revision. The run's manifest still holds the old one, so adoption answers `assist.anchor_changed` although the node is exactly as it was. Setting the revision counter back is not safe: a run started while the adoption was active recorded the intermediate number, and a later edit would produce that number again for different content, so that run would wrongly see "unchanged".

**Decision:** `outline_nodes` gains `same_as_revision` (integer, nullable).
- It is set only by an undo that restored the node exactly: the node gets a new `revision`, and `same_as_revision` is set to the **effective** revision it had before the adoption. The record must therefore store the effective revision as "revision before": the adoption's own change clears the column, and a second adopt-and-undo cycle would otherwise lose the original number.
- Every other change to the node — edit, move, restore to another place — clears it, in the same statement that raises `revision`.
- The **effective revision** of a node is `same_as_revision` if set, else `revision`. Manifests record effective revisions, and the adoption checks and the "untouched" tests of section 4 compare effective revisions.
- `revision` itself never goes down, so no number is ever reused for different content.

Manifests saved before build step 3 remain valid: when they were written, a node's actual and effective revisions matched. An exact undo records the earlier effective revision while increasing the actual revision used by the outline edit endpoints. A gap restored elsewhere has no equivalence to its earlier revision. Downgrading to 0012 discards the equivalences and removes the report version tag so the older app can read the reports. After upgrading again, a run that depended on a discarded equivalence answers `assist.anchor_changed`.

Other points:
- After a partial undo, adopting again passes the same checks as any adoption. Where a kept node still sits in the span, or a replaced gap was not brought back, the anchor is not what the run saw and the answer is `assist.anchor_changed`; the author runs the tool again. Where the checks pass, a kept card is not reused: if the author sends the card again, a second card is created. The client should leave the card out of the request when the first one was kept.
- After the run is erased the item has no content, so it cannot be adopted again (`assist.not_adoptable`), with or without an undo.
- An item whose adoption is active answers `409 assist.already_adopted`, now with `params.adoption_id`, so that the client can offer the undo. Deleting the adopted nodes by hand no longer makes the item adoptable again by itself: the adoption may also have fixed an anchor, replaced a gap or created a card, and the undo is what reverses those. This replaces the behaviour described in the Task 013 follow-up.

## 6. Deletion, erasure, ownership and export

- **Erasing a run** (`DELETE /assist/runs/{id}`) wipes the run's and its items' content, as today. The adoption records of its items stay, untouched: they hold no content. What was adopted stays the author's, and it can still be undone afterwards. For an erased run, the adoption list shows the tool, the time and the counts, and no title.
- **Undo removes by soft deletion**, like every other deletion of nodes and cards (`AGENTS.md` rule 9). A replaced gap can be brought back because it was soft-deleted.
- **If soft-deleted rows are ever purged** (no such feature exists), the purge must not remove a gap that an active adoption record names; or, if it does, the undo reports that gap as gone.
- **Deleting a project** soft-deletes the project; its adoption records go with it like its other child rows.
- **Ownership.** `assist_adoptions` is an owned project-child table: `owner_id`, `UNIQUE (id, owner_id)`, a composite foreign key to its item, access only through the shared repository. It is registered in the isolation suite and each of its routes is exercised there. Another user's adoption answers 404.
- **Export.** Adoption records are not part of a bundle, for the same reason assist runs are not: they refer to items that are not exported, and a bundle regenerates every id. An imported project has no adoption history and nothing in it can be undone as an adoption. The Markdown export is unaffected. Nodes removed by an undo are deleted nodes and are not exported.
- **Logs** carry ids, counts and error codes only.

## 7. The `picked` fix

Found by reading the code. `PATCH /assist/runs/{id}/items/{item_id}` accepts `picked` for options and proposals (`ITEM_STATES` in `app/services/assist/tools.py`). Adoption has no other way to know that an `arrange` ordering was applied, since moved pieces carry no `origin_item_id`, so `adopt_item` reads `state == "picked"` as "already adopted". An ordering that the author only marked as picked can then never be adopted. The opposite also holds: setting an adopted ordering back to `open` hides the adoption.

The cause is one field with two meanings. They are separated:

- **Adopted** is decided only by an active adoption record (plus the rule for older adoptions in section 3). `adopt_item` no longer reads `state`.
- **`picked` stays what `outline-and-assist.md` D4 says it is:** the author's verdict on an item. The client may set it, for example after sending an option to the idea pool. Adoption sets it as a convenience; undo sets it back to `open`.
- While an item has an active adoption, a `PATCH` that changes its `state` is refused with `409 assist.already_adopted`. Changing the `note` is still allowed.
- Item output gains `adoption_id` (the active adoption, or null), so a client can tell "marked" from "adopted".

This is part of build step 1.

## 8. API

Under `/api/projects/{project_id}/assist`. All error answers use the standard envelope; new codes get messages in both locales.

- `POST /runs/{run_id}/items/{item_id}/adopt` — request unchanged. The response gains `adoption: {id, created_at}`.
- `GET /adoptions` — newest first; filters `active` and `item_id`; paged. Each entry: `id`, `item_id`, `run_id` (null when the run is erased), `tool`, `created_at`, `undone_at`, and counts: `nodes_created`, `cards_created`, `pieces_placed`, `anchor_fixed`, `gap_replaced`.
- `GET /adoptions/{id}` — the entry and the effect ids that resolve within the project, including soft-deleted rows. While it is active, the **preview** gives each resolved effect its status (`untouched`, `changed`, or `gone`) and says whether an undo now would be complete. A changed effect gives a reason (`edited`, `moved`, `has_children`, `referenced`, or `replaced` with the replacing adoption's id). The gap response reports its parent's status, distinguishing a top-level gap from a missing parent. For an undone record, the detail includes its report.
- `POST /adoptions/{id}/undo` — body `{keep_edited?: bool}`, default false. `200` with the report: `removed_node_ids`, `removed_entity_ids`, `unplaced_node_ids`, `unplaced_elsewhere_node_ids` (those of `unplaced_node_ids` that did not return to their saved slot), `kept` (id, kind, reason), `anchor` (`restored`, `shared`, `kept`, `gone` or null) and `gap` (`restored`, `restored_elsewhere`, `kept`, `gone` or null), and `complete`. The preview and confirmation response also show `unplaced_elsewhere_node_ids`.
  - `409 assist.adoption_edited` with `params.kept` when something was changed and `keep_edited` is false. The preview and the 409 both include the planned `anchor`, `gap`, `gap_destination`, and `complete` values for the undo. `gap_destination` is null if the gap will stay where it is or is gone. Otherwise it gives `unplaced`, `parent_id`, and the placement's `after_id` or `before_id`, and the successful report includes the same destination.
  - `409 assist.already_undone`.
- `PATCH /runs/{run_id}/items/{item_id}` — as section 7.

The `/adoptions` endpoints return ids and metadata only. The client reads node and card text from the outline and entity endpoints by id.

## 9. What must be tested

All with the fake adapter and scripted outputs, on both databases.

- **Record.** The gap's recorded siblings are never nodes of the same adoption. Each adopting tool writes exactly one record with the right effects: `bridge` into a span; `bridge` replacing an open gap; `justify`, `flesh_out` and `ground_emotion` with and without `fix_anchor`; an anchor already `fixed` records the request with `changed: false`; `enrich_cast` with its card, placed and unplaced; `import_outline`; `free_question` options; `arrange` with pieces and gaps; an `arrange` ordering with no moves writes a record with empty effects, blocks a second adoption of the item and can be undone. A failed adoption writes none. The tool-enumeration test of section 3. The stored `effects` and reports contain no text field.
- **Full undo** restores the outline to what it was: same live node ids, same parents and sibling order, same states, the gap back with its id; the card gone; `arrange` pieces unplaced again in their earlier order.
  A node created or made unplaced while an `arrange` adoption is active gets a number above every saved number; undoing several active `arrange` adoptions in any order, with new pieces and `enrich_cast` adoptions in between, restores the earlier order and reports `complete: true`; arrange, add pieces, arrange those, undo, adopt the same option again succeeds. Stored `effects` are byte-identical before and after every later operation. A reused number set up by hand: the returning piece goes first; without free space it goes to the end, is listed in `unplaced_elsewhere_node_ids` and the undo is not complete.
- **Edits after adoption.** A created node edited; moved; given a child by the author; given children by a later adoption. A card edited; a card referred to by another node or card. An anchor edited after `fix_anchor`. A placed piece moved again, or given a child. In each case: `409` with the right ids and nothing changed; with `keep_edited` the changed things stay, the rest is reversed, and the place (anchor state, gap) is not restored while a node is kept.
- **A card used by a kept node.** `enrich_cast` creates a card and two nodes that refer to it; the author rewrites one node. The preview and the `409` list that node as `edited` **and the card as `referenced`**. With `keep_edited` the edited node and the card stay, and the other node is removed. If instead both nodes are untouched, the undo removes the nodes and the card.
- **Shared anchor.** Two adoptions fix the same anchor. Undoing either leaves it `fixed` and reports `shared`; undoing the other then sets the earlier state back. Both orders.
- **Gone things.** Nodes deleted by hand, anchor deleted, parent of the gap deleted or at the depth limit (gap returns unplaced), everything gone (undo closes the record).
- **Stacked adoptions, both orders**, with the outline compared node by node against the table in section 4. *Children added:* later first ends with the outline as before the first adoption; earlier first answers `409` (`has_children`) and, with `keep_edited`, keeps the shared node. *Open node replaced:* later first ends with the original gap back and neither adoption's nodes; earlier first answers `409` with `replaced` and the later adoption's id, does not bring the original gap back, and after the second undo leaves the first adoption's `open` node where the gap was. The same two orders for `arrange` followed by `bridge` on a gap it created. A replaced node whose replacing adoption was undone in part is still `replaced`.
- **Adopting again.** After a full undo: the same item, and another item of the same run, for each tool. Before build step 3, `fix_anchor` and `arrange` cases answer `assist.anchor_changed`; after it they succeed. A run started while an adoption was active sees the undone node as changed. A node edited after an undo no longer matches any older manifest.
- **`picked`.** An `arrange` ordering marked `picked` by `PATCH` can be adopted. An adopted item cannot have its state changed by `PATCH`; its note can. An active adoption answers `assist.already_adopted` with the adoption id, also after its nodes were deleted by hand. An adoption from before the table still counts as adopted while its nodes live; an item with an undone record and kept nodes does not. An `arrange` adoption from before the table that only moved pieces reads as not adopted, and adopting it again answers `assist.anchor_changed`.
- **Erasure.** Erasing the run keeps the record and the adopted content; undo still works; adopting again does not.
- **Isolation and routes.** The table and all three routes in the isolation suite; another user's adoption is 404; an adoption of another project of the same owner is 404 under this project.
- **Export and import.** A bundle contains no adoption data; an imported project lists no adoptions.
- **Concurrency.** Two undo requests for one adoption: one succeeds, one answers `assist.already_undone`. Undo and adopt of the same item cannot interleave (project lock).
- No content in logs at DEBUG.

## 10. Build order

Each step is one PR.

1. **Adoption record.** Migration: the `assist_adoptions` table. Every adoption writes its record in the same transaction; "adopted" is read from it; the `picked` fix (section 7); `adoption_id` on items; `GET /adoptions` and `GET /adoptions/{id}` without the preview; isolation registration. *Architect final review* (new owned table).
2. **Undo.** The classification, the preview, `POST /adoptions/{id}/undo`, restoring a soft-deleted gap in the outline store. No migration. *Architect final review* (it removes and restores the author's nodes in bulk; a mistake here loses work).
3. **Adopting again.** Migration: add `outline_nodes.same_as_revision`. Effective revisions in manifests, in the adoption checks and in the undo's own tests. *Architect final review* (changes what the adoption checks compare).

Step 1 can be dispatched as soon as this design is merged. **Step 2 is dispatched directly after step 1**, with nothing in between: from step 1 on, deleting an adoption's nodes by hand no longer makes the item adoptable again, and until step 2 there is no undo to do it instead. Step 3 follows step 2. The outline screen of the frontend should not offer "adopt" before step 2 is merged.

## 11. Settled in review

- **Undo never removes content the author changed after the adoption** (D3). An undo that could also remove later edits after a warning was left out on purpose.
- **Deleting an adoption's nodes by hand no longer makes the item adoptable again; the undo does.** This changes behaviour merged with Task 013 and one of its tests.
- **All three steps get an architect final review**, although steps 2 and 3 add no table.
