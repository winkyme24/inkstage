# Task 012 — Adoption and `import_outline`

> 中文摘要：采纳写回，加"导入大纲"工具。作者选中一个方案（可以先改）后，把它的节点写回脉络：写在求助时指定的位置，带上来源条目，替换掉被填上的空缺节点，需要时同时建人物卡。如果求助之后落点本身被改过，拒绝采纳；如果只是周围的节点被改过，告诉作者哪些变了，作者确认后仍可采纳。"导入大纲"把作者贴进来的大纲拆成节点，只拆不改；模型如果改了原话，那个节点会被标出来给作者看，而不是整批丢弃。依据 `docs/design/outline-and-assist.md` 第 4、6 节和第 16 节第 3 步。

**Prerequisite:** Task 011 merged. **Read `docs/design/outline-and-assist.md` (D3, §4 `import_outline`, §6, §13 `import_outline`, §14 "Adoption") and the Task 011 code first.**

**Review:** writes owned rows from model output → coordinator review, then architect final review; the architect also reviews the `import_outline` prompt.

> **Confirmed by the architect (2026-12-06), with one refinement — two levels, not one:**
> 3. "The outline changed" is checked at adoption in two parts.
>    - **The anchor itself — always refused if changed** (`assist.anchor_changed`, 409). Writing there would no longer mean what the option meant.
>      - `{node_id}`: the node is gone, or its `revision` differs from the manifest.
>      - span or place `{parent_id, after_id, before_id}`: the parent or either end is gone or has a different `revision`; an end is no longer a child of that parent; or the live siblings strictly between the ends are not exactly the manifest's `span` list (same ids, same order, same revisions).
>      - `{}`: nothing to check.
>    - **The rest of the surroundings — refused unless the author accepts** (`assist.outline_changed`, 409, with `params: {changed: [ids], added: [ids], removed: [ids]}`). Compare context part 3, minus the anchor nodes, with the manifest: a different `revision`, a node gone, or a different set of ids. The author may send the same request with `accept_changes: true` to adopt anyway. An author who fixed a typo upstream while the run was working must not lose the option they liked.
>    - **Not compared:** cards, rules, and the map outside part 3. Renumbering never counts (revisions do not move).

## Scope

### 1. `POST /api/projects/{project_id}/assist/runs/{run_id}/items/{item_id}/adopt`

Body: the item's nodes as the author wants them (edited or not), and optionally `accept_changes: true`; validated with the outline node models and the shared text type; for items that propose cards, the cards as entity create payloads. One write transaction through `project_writer()`, the outline store and the entity store:
- Refused with `assist.anchor_changed` (409) or, without `accept_changes`, `assist.outline_changed` (409) as defined in confirmation 3; with `assist.not_adoptable` (409) when the item is not an `option`/`proposal`, is erased, or its run did not succeed or has no anchor the tool can write to.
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

Registered in the Task 011 tool registry. Anchor: a place (`{parent_id, after_id, before_id}`) or `{}` (end of the root level). Input: `{text (1–30 000)}`. Catalogue role `assist`, tier `fast`. Output: one `option` holding the nodes, nested when the text has parts, each `fixed` / `rough` / `open` as the design says. Prompt `server/app/prompts/import_outline.md` (versioned, English, shared frame, design §13 instruction). The tool must not improve the author's outline, and the server checks it per node: a node's `body`, whitespace-normalised, must occur in the pasted text. A node that fails is **kept and marked `altered: true`** in the item's content, so the author sees exactly which nodes the model reworded and can correct them in the adoption body; the import is not thrown away for one deviation. Titles are short labels and are not checked beyond the usual limits. The run is `partial` when any node is `altered`.

### 3. Undo by origin

`GET /api/projects/{project_id}/outline/nodes?origin_item_id=…` lists the nodes from one adoption, so a client can delete them as a group with the existing endpoints. No new delete endpoint.

## Tests required

Design §14 "Adoption" and `import_outline`, fake adapter, both engines:
- Nodes land at the anchor for a span, a node anchor and a place; order kept; `origin_item_id` set; replaced `open` node removed; pinned and fixed neighbours untouched.
- Anchor: refused with `assist.anchor_changed` when the anchored node or an end of the span was edited, moved or deleted, or when a node was inserted into or removed from the span — with and without `accept_changes`.
- Surroundings: refused with `assist.outline_changed` and the three id lists when a surrounding node's revision changed, when one was deleted, when one was added or moved in; adopted when the same request carries `accept_changes: true`.
- **Not** refused when only a sibling group was renumbered, when a card or rule changed, or when an unrelated part of the outline changed.
- Cards and nodes created together in one transaction; a failure in either rolls back both.
- Edited nodes in the body are validated; over-depth refused; adopting a finding, an erased item or twice refused.
- `import_outline`: nesting preserved; states mapped; a scripted output that rewrites one node's body marks that node `altered` and the run `partial`, and keeps the others; the run works on an empty project.
- Isolation: another user's run or item → 404 on adopt; adoption cannot reference another project's entity.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- An author can paste an outline and get nodes, ask a question with options and write a chosen option into the outline, and find and remove what one adoption wrote.
- No migration. CI green on both databases.

## Out of scope

The other tools (`bridge`, `justify` … — design step 4 onwards), sending an option to the idea pool (existing endpoints), the frontend.
