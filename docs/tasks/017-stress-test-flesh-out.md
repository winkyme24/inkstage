# Task 017 — `stress_test` and `flesh_out`

> 中文摘要：第 5 步的两个工具。`stress_test`：给大纲已经清楚的作者用，像一个想相信故事、但不会被糊弄的读者那样读一段（或整条）脉络，只报问题：没人会信的衔接、缺失的原因、开了没收的线、还没被挣到的"必须到达"节点、没有理由的人物行为、和人物卡矛盾的地方；每条挂在一两个节点上，分 hard / soft / minor，按项目的逻辑严格度过滤；没问题就返回空列表。`flesh_out`：把一个单薄的节点展开成里面的细拍子（子节点），只在节点之内，不往后推进故事。两个都没有迁移。提示词由架构师填写。依据 `docs/design/outline-and-assist.md` 第 4、5、13 节和第 16 节第 5 步。

**Prerequisite:** Tasks 013 and 014 merged (they are). Independent of Task 018 (`arrange`) apart from the tool registry, where both add entries: whichever merges second rebases. **No migration.** **Read `docs/design/outline-and-assist.md` (D2, D3, §4 `stress_test` / `flesh_out` and "Item content" → Finding, §5, §6, §13, §14) and the assist code (`app/services/assist/`, `app/prompts/`) first.**

**Review:** coordinator review, then architect final review; the architect writes and reviews the prompts.

> **Prompts: the architect writes the wording into §3 before dispatch.** Until then this task is not dispatched.
>
> **Architect to confirm** (coordinator's proposed reading in brackets):
> 1. Severity by the project's logic rigour. [The prompt states the rigour; the server also filters: `low` keeps `hard`; `medium` keeps `hard` and `soft`; `high` keeps all. The number of findings removed by the filter is stored on the run as `filtered` (in `options`, no migration) so the author can see that more exists.]
> 2. Second review for `stress_test` (design §4 "may use the same second review"). [Not in this task: the router's `avoid` and reconcile are step 7. `options.second_review` is accepted and stored and has no effect yet; the task for step 7 wires it.]
> 3. Which rules `stress_test` receives. [It is a review tool: rules whose `applies_to` is null or one of the checks it performs — `logic`, `motive`, `setting`, `knowledge`, `thread`, `earned`. `flesh_out` is a generator and receives every rule.]

## Scope

### 1. Tools

| Code | Anchor | Input | Items | Role / tier | `max_tokens` |
| --- | --- | --- | --- | --- | --- |
| `stress_test` | span or `{}` | `{note? (≤ 2 000)}` | 0–30 `finding` | `review.logic` / `strong` | 10 000 |
| `flesh_out` | node `{node_id}` | `{note? (≤ 2 000)}` | 2–3 `option` | `assist` / `strong` | 12 000 |

`flesh_out` uses `_options.md` and the D3 option shape; adoption writes the beats as children of the anchored node with `fix_anchor` available (Task 012, unchanged). Exactly one `surprise` per valid run, as for the other generators.

### 2. Findings (design §4 "Item content")

New item model for outline findings: `check` (`logic` / `motive` / `setting` / `knowledge` / `thread` / `earned`), `severity` (`hard` / `soft` / `minor`), `problem` (1–2 000), `suggestion` (optional, ≤ 2 000), `node_ids` (1–2 node ids). Server checks:
- every id in `node_ids` must be a node in the run's manifest map; a finding whose ids are all unknown is dropped (`partial`); unknown ids among known ones are removed;
- duplicate findings (same check and same node ids, case-folded problem text equal) are dropped silently;
- severity filtered per confirmation 1;
- an **empty list is a valid, successful run** (not `unparseable_output`) — "an empty list is a good answer".

Findings are not adoptable (Task 012 already refuses non-options). Their states are `open` / `ignored` / `fixed` through the existing item PATCH. Turning a finding into an `open` node, or handing it to `bridge` / `justify`, is done by the client with the existing endpoints.

### 3. Prompts (architect's wording)

`server/app/prompts/stress_test.md`, `flesh_out.md`, `version: 1`, after `_frame.md` (and `_options.md` for `flesh_out`), followed by the JSON output format.

`stress_test.md`:
```
(architect to write)
```

`flesh_out.md`:
```
(architect to write)
```

### 4. Context

`stress_test` with a span sends the span's nodes and their descendants as HERE; with `{}` the whole outline's bodies are sent as HERE up to the existing caps (design §5 part 3 rules apply around the stretch). `flesh_out` sends the node and its existing children as HERE, as for the other node tools.

## Tests required

Fake adapter, scripted outputs, both engines:
- `stress_test`: findings stored with all fields; unknown node ids removed / finding dropped → `partial`; duplicates dropped; severity filter per rigour with `filtered` count; empty list → `succeeded` with zero items; rules sent are only the matching ones; role `review.logic` used; `second_review` stored without effect.
- `flesh_out`: 2–3 options, one surprise; adoption lands as children of the node; `fix_anchor` works.
- Both run on a project with two nodes and nothing else.
- Prompt sent contains frame (+ options) + tool text; manifest records the versions.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

An author can ask where their outline will not hold and get findings tied to nodes, and can open a thin node into beats and adopt them. No migration. CI green on both databases.

## Out of scope

Second review and reconcile (step 7), `arrange` (Task 018), passage reviews, the frontend.
