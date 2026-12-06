# Task 012 — Adoption and `import_outline`

> 中文摘要：采纳写回，加"导入大纲"工具。作者选中一个方案（可以先改）后，把它的节点写回脉络：写在求助时指定的位置，带上来源条目，替换掉被填上的空缺节点，需要时同时建人物卡；如果求助之后周围的脉络被改过（节点 revision 变了，或有节点增删移动），拒绝采纳，请作者重跑或手动写入。"导入大纲"把作者贴进来的大纲拆成节点，只拆不改。依据 `docs/design/outline-and-assist.md` 第 4、6 节和第 16 节第 3 步。

**Prerequisite:** Task 011 merged. **Read `docs/design/outline-and-assist.md` (D3, §4 `import_outline`, §6, §13 `import_outline`, §14 "Adoption") and the Task 011 code first.**

**Review:** writes owned rows from model output → coordinator review, then architect final review; the architect also reviews the `import_outline` prompt.

> **Architect to confirm before dispatch** (coordinator's proposed reading in brackets):
> 3. "The outline around the anchor changed" (§6). [At adoption, re-assemble the surroundings (Task 011 context part 3) and compare with the manifest: refused if any node in it has a different `revision`, if a node in it is gone, or if the set of surrounding node ids differs (a node added, moved in or out). Changes to cards, rules or the rest of the map do not block adoption.]

## Scope

### 1. `POST /api/projects/{project_id}/assist/runs/{run_id}/items/{item_id}/adopt`

Body: the item's nodes as the author wants them (edited or not), validated with the outline node models and the shared text type; for items that propose cards, the cards as entity create payloads. One write transaction through `project_writer()`, the outline store and the entity store:
- Refused with `assist.outline_changed` (409) when the surroundings changed (confirmation 3), with `assist.not_adoptable` (409) when the item is not an `option`/`proposal`, is erased, or its run did not succeed or has no anchor the tool can write to.
- Nodes are created with `origin_item_id` = the item, at the run's anchor:
  - `bridge`-style span anchor `{parent_id, after_id, before_id}`: between the two ends, in order.
  - Node anchor `{node_id}` (`justify`, `flesh_out`, `ground_emotion`, and `free_question` options with a node anchor): as children of the anchored node, appended; the anchored node may be updated from `open`/`rough` to `fixed` if the body says so.
  - `import_outline`: at the given place.
- An `open` node that the option fills is removed (soft delete) — only when the anchor is that node or the span contains exactly it.
- **Never** changes a pinned or fixed node other than the anchor (tested).
- Proposed cards are created through the entity store in the same transaction; node `entity_ids` may refer to them by a bundle-local key in the body (`"new:<n>"`) which the server maps.
- The item becomes `picked`. Adopting twice is refused (`assist.already_adopted`, 409).
- Depth, cycle and unplaced invariants of Task 009 hold; a violation is the usual field error.

### 2. `import_outline`

Registered in the Task 011 tool registry. Anchor: a place (`{parent_id, after_id, before_id}`) or `{}` (end of the root level). Input: `{text (1–30 000)}`. Catalogue role `assist`, tier `fast`. Output: one `option` holding the nodes, nested when the text has parts, each `fixed` / `rough` / `open` as the design says. Prompt `server/app/prompts/import_outline.md` (versioned, English, shared frame, design §13 instruction). The server checks that every node's title and body are drawn from the pasted text (each node's text, whitespace-normalised, occurs in the input; otherwise the item is invalid → dropped / `partial`) — the tool must not improve the author's outline.

### 3. Undo by origin

`GET /api/projects/{project_id}/outline/nodes?origin_item_id=…` lists the nodes from one adoption, so a client can delete them as a group with the existing endpoints. No new delete endpoint.

## Tests required

Design §14 "Adoption" and `import_outline`, fake adapter, both engines:
- Nodes land at the anchor for a span, a node anchor and a place; order kept; `origin_item_id` set; replaced `open` node removed; pinned and fixed neighbours untouched.
- Refused when a surrounding node's revision changed, when one was deleted, when one was added or moved into the surroundings; **not** refused when only a sibling group was renumbered or when an unrelated part of the outline changed.
- Cards and nodes created together in one transaction; a failure in either rolls back both.
- Edited nodes in the body are validated; over-depth refused; adopting a finding, an erased item or twice refused.
- `import_outline`: nesting preserved; states mapped; a scripted output that rewrites the author's text is dropped; the run works on an empty project.
- Isolation: another user's run or item → 404 on adopt; adoption cannot reference another project's entity.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- An author can paste an outline and get nodes, ask a question with options and write a chosen option into the outline, and find and remove what one adoption wrote.
- No migration. CI green on both databases.

## Out of scope

The other tools (`bridge`, `justify` … — design step 4 onwards), sending an option to the idea pool (existing endpoints), the frontend.
