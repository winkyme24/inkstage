# Task 013 — `bridge`, `justify`, `ground_emotion`

> 中文摘要：作者最想要的三个求助工具。`bridge`：脉络上两点之间想不通怎么走过去，给 3–5 条路，每条是一小串能写回脉络的节点；`justify`：某个节点必须成立（比如"他失踪多年"），但作者想不通怎么让人信，给 3–5 种原因，并分别说明为什么会发生、为什么能维持那么久；`ground_emotion`：节点的"用意"是一种情绪或转折，给 3–5 组具体的事件和画面把它落地。每条方案都按设计 D3 写明凭什么站得住、用了哪些已有的人和事、一举几得、为后面埋了什么、代价和冲突。开头一节 §0 处理任务 012 终审留下的三处修补。提示词文字由架构师定稿后写进本文件。依据 `docs/design/outline-and-assist.md` D2、D3、第 4、6、13 节和第 16 节第 4 步。

**Prerequisite:** Task 012 merged. Task 014 (`enrich_cast`) follows this task. Task 010 runs in parallel (no shared files beyond locales). **Read `docs/design/outline-and-assist.md` (D2, D3, §4 notes on `bridge` / `justify` / `ground_emotion`, §6, §13, §14, §15) and the Task 011–012 code (`app/services/assist/`, `app/prompts/`) first.**

**Review:** coordinator review (`docs/workflow.md` rule 2). The prompts in §2 are the architect's wording; use them as written.

> **Prompts: written by the architect in §2 (2026-12-06). Use the wording as given.** Two small changes to the scope came with them: `justify` takes an optional `purpose`, and §3 fixes what "here" contains for each anchor.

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
| `justify` | node `{node_id}` | `{need (1–2 000): what must be true and for how long, purpose? (≤ 2 000): what it is for in the story}` | 3–5 `option` | 12 000 |
| `ground_emotion` | node `{node_id}`; the node must have a non-empty `purpose` (else field error `assist_purpose_required`) | `{note? (≤ 2 000)}` | 3–5 `option` | 10 000 |

Server-side checks on the returned items (invalid items dropped → `partial`, as for every tool):
- Exactly one option has `flavour: "surprise"` in a valid run; if the model returns none or several, the run is `partial` (keep the items).
- `justify`: each option carries the two parts of `holds_because` the design requires. Extend the option model **for `justify` only** with `why_it_happens` and `why_it_lasts` (both required, non-empty) and `cause_kind` (`outside_constraint` / `own_choice` / `false_belief` / `changed_identity` / `duty` / `other`). Two options with the same `cause_kind` (other than `other`) → the run is `partial`.
- `ground_emotion`: proposed nodes must be concrete; no server check beyond the shared shape.

Adoption uses Task 012 unchanged: `bridge` writes between the ends (or at the place), `justify` and `ground_emotion` write children of the anchored node (and may `fix_anchor`).

### 2. Prompts (architect's wording — use as written)

Files `server/app/prompts/bridge.md`, `justify.md`, `ground_emotion.md`, each `version: 1`. The system prompt is `_frame.md` + the tool file + `_options.md`, as for `free_question` with options.

`bridge.md`:
```
The author knows where this stretch of the story starts and where it has to arrive, and cannot
see how to get from one to the other.
In SURROUNDINGS, "here" lists the starting node first and the destination node last, with any
nodes the author already has between them. If only one end is given, the other side is open:
carry on from the given node, or lead up to it, whichever its place in the outline shows.
AUTHOR TEXT may say what the stretch must achieve.

Propose three to five ways across. Each way is the nodes that belong between the two ends, in
order: as few as will carry it, usually two to five.
- Start from the starting node as it stands and arrive at the destination as it stands. Do not
  alter either end to make the crossing easier.
- Keep and use any node already between them, unless it is marked open.
- Every step must follow from the one before. A reader should be able to say why each thing
  happens. Do not let the destination arrive by luck, through a stranger, or because a
  character suddenly acts unlike themselves. If someone has to change their mind, show what
  changes it.
- Mind what each character knows at each step. Nobody may act on something they have not yet
  learned.
- Do not use up or contradict anything the downstream nodes still need.
The obvious route may appear once. Each of the others must find a different engine for the
crossing: a different character driving it, a different pressure, or a different order in
which things come to light.
```

`justify.md`:
```
The author needs something to be true in the story and cannot yet make it believable. It is the
node in "here" together with what AUTHOR TEXT says under "need". The node's own purpose, and
"purpose" in AUTHOR TEXT, say what it is for.
Do not question whether it should happen. Your work is to make a careful reader believe it.

Propose three to five causes. Each is the nodes that establish it, to be written beneath the
node: what happens, in order, so that it becomes true and stays true.
For each cause answer two questions separately:
- why_it_happens: what brings it about.
- why_it_lasts: why it stays so for as long as the author needs. Why does the character not
  undo it? Why does nobody else undo it for them? What would have to change for it to end?
A cause that would not survive the character simply deciding otherwise is not an answer.
A cause the character has every reason and every means to escape is not an answer.
Name the kind of cause in cause_kind:
- outside_constraint: something holds them;
- own_choice: they will not, for a reason that is theirs;
- false_belief: they, or the others, believe something that is not so;
- changed_identity: to the world, they are no longer who they were;
- duty: they have taken something on and cannot put it down;
- other.
No two causes may be of the same kind.
Prefer a cause that comes out of who the character already is in CAST and what already happened
upstream: their wants, their fears, their debts, something they did. The strongest cause is one
the reader could have seen coming and did not.
In "does", say how the cause serves each purpose the author gave, one entry for each purpose.
In "costs", include how it could end: what would release it, and what that moment would look
like. Make sure the ending it implies does not contradict a downstream node.
```

`ground_emotion.md`:
```
The node in "here" has a purpose: a feeling, or a turn between people, that the author wants
the reader to have. Stated outright it will not land. Find what happens that makes the reader
feel it without being told.
AUTHOR TEXT may add what the author has in mind.

Propose three to five ways. Each is one to three nodes, to be written beneath the node: a
concrete event, an action, an object, something said or left unsaid.
- Show it through what someone does, fails to do, keeps, or avoids. Not through a character
  explaining how they feel, and not through weather or scenery standing in for feeling.
- Use what the story already has: an object seen upstream, a habit from a card, a promise made
  earlier, a place these people share. A detail the reader has met before carries more than a
  new one.
- Be specific to these people. If the idea would fit any two characters in any story, it is
  not there yet.
- Understatement is stronger than display. Prefer the smaller gesture.
- Stay inside the node. Do not move the story past what the node says happens.
In holds_because, say why this will make the reader feel it. In sets_up, say where the same
detail could come back later.
```

Output format, appended to each tool file after the text above (the options block comes from `_options.md`):
- `bridge.md` and `ground_emotion.md`: `Return only a JSON object with an items array. Each element has kind "option" and content. An option has title, flavour ("expected" or "surprise"), a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.`
- `justify.md`: the same, with `string why_it_happens, why_it_lasts and cause_kind fields` added, and `holds_because` kept as a one-line summary of the two.

### 3. Manifest and context

The prompts rely on exactly this, so it is part of the contract and tested:
- `bridge`, two ends: `here` = the starting node, then the nodes between, then the destination node, **each in full whatever its state**. Today the destination is sent in full only when it is fixed or pinned (it comes from the downstream list); a `rough` destination must be sent too.
- `bridge`, one end (a place): `here` = that one node.
- Node anchor (`justify`, `ground_emotion`): `here` = the node, then its live children in order.
- The ends and the children in `here` are not repeated in `upstream` or `downstream`.
- The staleness checks of Task 012 are unchanged: the ends are anchor nodes already; children of an anchored node count as surroundings.

Record prompt versions as now (frame, options, tool).

## Tests required

Fake adapter, scripted outputs, both engines:
- §0 a–c as listed there.
- Each tool: accepted anchors only (wrong shape → field error); input limits; a valid scripted run gives 3–5 options with the D3 fields; zero or two surprises → `partial`; one invalid option dropped → `partial`; all invalid → `assist.unparseable_output`; truncated → `assist.output_truncated`.
- `justify`: missing `why_it_lasts` drops the option; duplicate `cause_kind` → `partial`.
- `ground_emotion`: node without `purpose` refused at enqueue.
- Adoption round trip per tool: `bridge` lands between the ends; `justify` / `ground_emotion` land as children; `fix_anchor` settles the node.
- Every tool runs on a project with two nodes and nothing else (design §14).
- The prompt sent contains frame + tool text + options, and the manifest lists all three versions; each tool file's text equals §2.
- Context: for a two-ended `bridge`, a `rough` destination appears in `here` in full, last; a node anchor's children appear in `here`; nothing in `here` is duplicated in `upstream` or `downstream`.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- On their own outline, through the API, the author can ask how to get from one node to another, how to make a node hold, and how to make a node's feeling concrete, and write a chosen way into the outline.
- No migration. CI green on both databases. Then the owner runs the trial in design §15 (after Task 014).

## Out of scope

`enrich_cast` (Task 014), `stress_test`, `flesh_out`, `arrange`, `guide`, reviews, online verification, the frontend.
