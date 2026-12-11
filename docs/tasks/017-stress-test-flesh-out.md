# Task 017 — `stress_test` and `flesh_out`

> 中文摘要：第 5 步的两个工具。`stress_test`：给大纲已经清楚的作者用，像一个想相信故事、但不会被糊弄的读者那样读一段（或整条）脉络，只报问题：没人会信的衔接、缺失的原因、开了没收的线、还没被挣到的"必须到达"节点、没有理由的人物行为、和人物卡矛盾的地方；每条挂在一两个节点上，分 hard / soft / minor，提示词按项目的逻辑严格度决定报到哪一级，服务器不再过滤；没问题就返回空列表。`flesh_out`：把一个单薄的节点展开成里面的细拍子（子节点），只在节点之内，不往后推进故事。两个都没有迁移。提示词由架构师填写。依据 `docs/design/outline-and-assist.md` 第 4、5、13 节和第 16 节第 5 步。

**Prerequisite:** Tasks 013 and 014 merged (they are). Independent of Task 018 (`arrange`) apart from the tool registry, where both add entries: whichever merges second rebases. **No migration.** **Read `docs/design/outline-and-assist.md` (D2, D3, §4 `stress_test` / `flesh_out` and "Item content" → Finding, §5, §6, §13, §14) and the assist code (`app/services/assist/`, `app/prompts/`) first.**

**Review:** coordinator review (`docs/workflow.md` rule 2: a tool on the existing runner, no migration). The prompts in §3 are the architect's wording; use them unchanged.

> **Architect's decisions (2026-12-11):**
> 1. **Severity and rigour: the server does not filter.** The prompt tells the model which severities to report at the project's rigour (that is where the saving is). Whatever valid findings come back are stored, all of them, with their severity. Nothing the author paid for is thrown away, and there is no `filtered` count. Showing fewer at lower rigour is the client's business.
> 2. **Second review: step 7**, as proposed. `options.second_review` stays what it is today for every tool: accepted, stored, without effect. Nothing in the run's response may suggest a second review took place.
> 3. **Rules: `stress_test` receives every rule** (`"all"`), like `flesh_out`. All five rule categories bear on an outline, and the rules are where the author has waived things. A waived matter must never come back as a finding.
> 4. **Checks.** A finding's `check` is one of `logic`, `motive`, `knowledge`, `setting`, `providence`, `thread`, `earned`. The first five are the rule categories, so an ignored finding can become a rule with the same `applies_to`; `thread` and `earned` become a rule with `applies_to` null.

## Scope

### 1. Tools

| Code | Anchor | Input | Items | Role / tier | `max_tokens` |
| --- | --- | --- | --- | --- | --- |
| `stress_test` | span or `{}` | `{note? (≤ 2 000)}` | 0–12 `finding` (keep at most 12) | `review.logic` / `strong` | 10 000 |
| `flesh_out` | node `{node_id}` | `{note? (≤ 2 000)}` | 2–3 `option` | `assist` / `strong` | 12 000 |

`flesh_out` uses `_options.md` and the D3 option shape; adoption writes the beats as children of the anchored node with `fix_anchor` available (Task 012, unchanged). Exactly one `surprise` per valid run, as for the other generators.

### 2. Findings (design §4 "Item content")

New item model for outline findings: `check` (`logic` / `motive` / `knowledge` / `setting` / `providence` / `thread` / `earned`), `severity` (`hard` / `soft` / `minor`), `problem` (1–2 000), `suggestion` (optional, ≤ 2 000), `node_ids` (1–2 node ids). Server checks:
- every id in `node_ids` must be a node in the run's manifest map; a finding whose ids are all unknown is dropped (`partial`); unknown ids among known ones are removed;
- duplicate findings (same check and same node ids, case-folded problem text equal) are dropped silently;
- no filtering by severity (decision 1); items are stored in the order returned;
- an **empty list is a valid, successful run** (not `unparseable_output`) — "an empty list is a good answer".

Findings are not adoptable (Task 012 already refuses non-options). Their states are `open` / `ignored` / `fixed` through the existing item PATCH. Turning a finding into an `open` node, or handing it to `bridge` / `justify`, is done by the client with the existing endpoints.

### 3. Prompts (architect's wording)

`server/app/prompts/stress_test.md`, `flesh_out.md`, `version: 1`, after `_frame.md` (and `_options.md` for `flesh_out`), followed by the JSON output format.

`stress_test.md`:
```
The author has a clear outline and wants to know, before writing it, where it will not hold.
In SURROUNDINGS, "here" is the stretch to test. Read it in order, together with what comes
before it, as a reader who wants to believe this story and will not be fooled.
AUTHOR TEXT may say what worries the author. Look there first, and do not stop there.

Report only these, one finding each:
- logic: a step that does not follow from what came before, or two things that cannot both be
  true.
- motive: a character does something and nothing so far gives them a reason; or they act
  against what their card or the earlier nodes establish and nothing is shown to change them.
- knowledge: a character acts on something they have not yet learned, or fails to act on
  something they know.
- setting: something contradicts a card, or the way this world has been said to work.
- providence: the story is carried over a difficulty by luck, a timely stranger or a
  convenient accident.
- thread: something is set up and never used or answered within the outline; or a later node
  depends on something that was never set up.
- earned: a pinned node arrives before the story has done what is needed for it to land.

What is not a finding:
- Anything RULES covers. The author has decided it. Do not report it and do not hint at it.
- An open node being empty. The author knows. Report it only if nothing could join what
  stands on either side of it.
- A rough node being loosely worded. Judge what it means to say.
- Taste: pace, style, whether a turn is fresh. Do not propose a different story.
- A doubt. If you are not sure a careful reader would stumble there, leave it out.

For each finding:
- node_ids: the one or two nodes where the reader would notice, by the ids shown in OUTLINE.
  For a thread, the node that opens it and, if there is one, the node where it should have
  been answered.
- problem: what the reader will not accept, and why, in two or three sentences that name the
  events. Do not retell the node.
- suggestion: the smallest change that would mend it: something shown earlier, a reason given,
  a fact moved. Not a rewrite. Leave it null if you do not see one.
- severity: "hard" if the story cannot be true as written: a contradiction, an impossibility,
  an act with no possible reason. "soft" if it can be true but a reader will doubt it. "minor"
  if a reader may notice and will not mind much.
PROJECT gives rigour. With rigour.logic "low" report hard findings only; with "medium", hard
and soft; with "high", all three. For setting findings use rigour.setting the same way.
Give at most twelve findings, the most serious first. If the stretch holds, return an empty
items array. An empty list is a good answer. Never invent a finding to have something to say.
```
Output format, appended: `Return only a JSON object with an items array. Each element has kind "finding" and content holding check ("logic", "motive", "knowledge", "setting", "providence", "thread" or "earned"), severity ("hard", "soft" or "minor"), problem, suggestion (a string or null) and node_ids (an array of one or two node ids).`

`flesh_out.md`:
```
The author has a node that says what happens and not yet how. They want the beats inside it.
In SURROUNDINGS, "here" gives the node first and then any children it already has.
AUTHOR TEXT may say what the author wants to see in it.

Propose two or three ways to open the node. Each way is the beats inside it, in order, as
three to seven child nodes.
- Stay inside the node. Begin where it begins and end where it ends. Everything the node says
  happens must happen. Do not carry the story past it, do not settle anything a later node
  settles, and do not add a turn that would change what comes after.
- A beat is one change: someone learns something, decides, loses or gains something, or two
  people stand differently to each other afterwards. If nothing has changed by the end of a
  beat, it is not a beat. "They arrive" and "they talk" are not beats.
- Keep the children the node already has, in their order, and build around them, unless they
  are marked open.
- Find the moment the node exists for and give it a beat of its own. Do not put it first: let
  something before it make it matter.
- If the node has a purpose, the beats together must do that to the reader. Say in "does"
  which beat carries it.
- Mind what each character knows at each beat.
The ways must differ in how the node is played, not in wording: whose eyes it is seen through,
where the weight falls, the order in which things come to light, or what is shown and what
happens out of sight.
```
Output format, appended: the same sentence as `bridge.md` (items of kind "option" with the D3 fields).

### 4. Context

`stress_test` with a span sends the span's nodes and their descendants as HERE; with `{}` the whole outline's bodies are sent as HERE up to the existing caps (design §5 part 3 rules apply around the stretch). `flesh_out` sends the node and its existing children as HERE, as for the other node tools.

## Tests required

Fake adapter, scripted outputs, both engines:
- `stress_test`: findings stored with all fields; unknown node ids removed / finding dropped → `partial`; duplicates dropped; more than 12 findings → the first 12 kept (`keep_at_most`, as for other tools; no `expected` range, so zero findings is not `partial`); findings of every severity are stored whatever the project's rigour; all seven `check` values accepted, others dropped; empty list → `succeeded` with zero items; every rule is sent; role `review.logic` used; `second_review` stored without effect.
- `flesh_out`: 2–3 options, one surprise; adoption lands as children of the node; `fix_anchor` works.
- Both run on a project with two nodes and nothing else.
- Prompt sent contains frame (+ options) + tool text; each prompt file's text equals §3 (same test as Tasks 013 and 014); manifest records the versions.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

An author can ask where their outline will not hold and get findings tied to nodes, and can open a thin node into beats and adopt them. No migration. CI green on both databases.

## Out of scope

Second review and reconcile (step 7), `arrange` (Task 018), passage reviews, the frontend.
