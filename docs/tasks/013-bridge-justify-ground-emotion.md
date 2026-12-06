# Task 013 — `bridge`, `justify`, `ground_emotion`

> 中文摘要：作者最想要的三个求助工具。`bridge`：脉络上两点之间想不通怎么走过去，给 3–5 条路，每条是一小串能写回脉络的节点；`justify`：某个节点必须成立（比如"他失踪多年"），但作者想不通怎么让人信，给 3–5 种原因，并分别说明为什么会发生、为什么能维持那么久；`ground_emotion`：节点的"用意"是一种情绪或转折，给 3–5 组具体的事件和画面把它落地。每条方案都按设计 D3 写明凭什么站得住、用了哪些已有的人和事、一举几得、为后面埋了什么、代价和冲突。开头一节 §0 处理任务 012 终审留下的三处修补。提示词文字由架构师定稿后写进本文件。依据 `docs/design/outline-and-assist.md` D2、D3、第 4、6、13 节和第 16 节第 4 步。

**Prerequisite:** Task 012 merged. Task 014 (`enrich_cast`) follows this task. Task 010 runs in parallel (no shared files beyond locales). **Read `docs/design/outline-and-assist.md` (D2, D3, §4 notes on `bridge` / `justify` / `ground_emotion`, §6, §13, §14, §15) and the Task 011–012 code (`app/services/assist/`, `app/prompts/`) first.**

**Review:** coordinator review, then architect final review; the architect reviews the prompts.

> **Prompts: architect to write the wording into §2 before dispatch.** Until then this task is not dispatched.

## 0. First, in its own commit: follow-ups from the Task 012 architect review

No migration.

**a. Orphans are an error in the full tree.** `outline_branches()` treats a node whose parent is not in the list as a root. Add an explicit parameter (e.g. `allow_orphans: bool = False`). Only callers that build a tree from a **subset** (such as one adoption's nodes) pass `True`. The full-tree paths (`outline_tree()`, `_subtree()`, context assembly, adoption checks) stay strict: a live node whose parent is not live raises (`RuntimeError`; it means corrupted data, not user error). Test both.

**b. Cap per adoption.** The total number of nodes in one adoption body, counting all nesting, is at most **500**. Over the limit → field error on `body.nodes` (`validation_failed`, type `assist_too_many_nodes`). Locale keys in both languages.

**c. Adopt again after undo.** `assist.already_adopted` applies only while at least one node written by that adoption is still live. When every node with that `origin_item_id` has been deleted (the author undid the adoption), adopting the same item again is allowed; the new nodes carry the same `origin_item_id`. Test: adopt → delete all its nodes → adopt again succeeds; adopt → delete some → still refused.

## Scope

### 1. Tools

Registered in the tool registry; each is a prompt file, an input model, item models and a `max_tokens`. All: catalogue role `assist`, tier `strong`, `rules: "all"`, options use the shared `_options.md` and the D3 option shape already defined in Task 011/012.

| Code | Anchor | Input | Items | `max_tokens` |
| --- | --- | --- | --- | --- |
| `bridge` | span `{parent_id, after_id, before_id}` with both `after_id` and `before_id` set (two ends under one parent), or a place with one end | `{note? (≤ 2 000): what the stretch must achieve}` | 3–5 `option` | 12 000 |
| `justify` | node `{node_id}` | `{need (1–2 000): what must be true and for how long}` | 3–5 `option` | 12 000 |
| `ground_emotion` | node `{node_id}`; the node must have a non-empty `purpose` (else field error `assist_purpose_required`) | `{note? (≤ 2 000)}` | 3–5 `option` | 10 000 |

Server-side checks on the returned items (invalid items dropped → `partial`, as for every tool):
- Exactly one option has `flavour: "surprise"` in a valid run; if the model returns none or several, the run is `partial` (keep the items).
- `justify`: each option carries the two parts of `holds_because` the design requires. Extend the option model **for `justify` only** with `why_it_happens` and `why_it_lasts` (both required, non-empty) and `cause_kind` (`outside_constraint` / `own_choice` / `false_belief` / `changed_identity` / `duty` / `other`). Two options with the same `cause_kind` (other than `other`) → the run is `partial`.
- `ground_emotion`: proposed nodes must be concrete; no server check beyond the shared shape.

Adoption uses Task 012 unchanged: `bridge` writes between the ends (or at the place), `justify` and `ground_emotion` write children of the anchored node (and may `fix_anchor`).

### 2. Prompts (architect's wording)

Files `server/app/prompts/bridge.md`, `justify.md`, `ground_emotion.md`, each `version: 1`, after `_frame.md` and with `_options.md`. The surroundings block already gives UPSTREAM / HERE / DOWNSTREAM.

`bridge.md`:
```
(architect to write)
```

`justify.md`:
```
(architect to write)
```

`ground_emotion.md`:
```
(architect to write)
```

Followed by the JSON output format for each tool, as for `free_question`.

### 3. Manifest and context

No change to context assembly beyond what the tools need: `bridge` with two ends sends both ends and the nodes between them as HERE; a node anchor sends the node and its children as HERE. Record prompt versions as now.

## Tests required

Fake adapter, scripted outputs, both engines:
- §0 a–c as listed there.
- Each tool: accepted anchors only (wrong shape → field error); input limits; a valid scripted run gives 3–5 options with the D3 fields; zero or two surprises → `partial`; one invalid option dropped → `partial`; all invalid → `assist.unparseable_output`; truncated → `assist.output_truncated`.
- `justify`: missing `why_it_lasts` drops the option; duplicate `cause_kind` → `partial`.
- `ground_emotion`: node without `purpose` refused at enqueue.
- Adoption round trip per tool: `bridge` lands between the ends; `justify` / `ground_emotion` land as children; `fix_anchor` settles the node.
- Every tool runs on a project with two nodes and nothing else (design §14).
- The prompt sent contains frame + options + tool text, and the manifest lists all three versions.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- On their own outline, through the API, the author can ask how to get from one node to another, how to make a node hold, and how to make a node's feeling concrete, and write a chosen way into the outline.
- No migration. CI green on both databases. Then the owner runs the trial in design §15 (after Task 014).

## Out of scope

`enrich_cast` (Task 014), `stress_test`, `flesh_out`, `arrange`, `guide`, reviews, online verification, the frontend.
