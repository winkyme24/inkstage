# Task 014 — `enrich_cast`

> 中文摘要：丰富人物。作者觉得世界里除了主角都是面具，这个工具先读出现有阵容缺什么（什么样的人、动机、力量来源、代际、谋生方式），再提出 3–5 个人物：各有自己想要的东西、站在自己立场上是对的、有不做的事、说明本来可能是什么套路人物以及为什么不是、跟已有的人和门派怎么连、从脉络哪里进场、带一小段支线节点。采纳一个人物时，人物卡和支线节点一起写进去。提示词由架构师定稿。依据 `docs/design/outline-and-assist.md` 第 4、5、6、13 节和第 16 节第 4 步。

**Prerequisite:** Task 013 merged. **Read `docs/design/outline-and-assist.md` (§4 `enrich_cast`, §5 part 4 "roster", §6, §13 `enrich_cast`) and the Task 011–013 code first.**

**Review:** coordinator review (`docs/workflow.md` rule 2). The prompt in §3 is the architect's wording; use it as written.

> **Confirmed by the architect (2026-12-06):**
> 1. The gap reading is an `answer` item (content `{text}`), first in the run, states `open` / `dismissed` — as proposed.
> 2. With the whole-outline anchor `{}`, a figure's side-line nodes are created **unplaced**, in the order given, and the card is created; the author places them or runs `arrange`. With a span anchor they are written at the span as for `bridge` — as proposed. Nothing is written at `enters_at`: it is information for the author, not an anchor.
> 3. A figure is an `option` that carries a card — agreed, with two changes:
>    - The content field is **`cards`** (a list with exactly one entry), not `card`. Task 012's adoption already checks `content["cards"]`.
>    - **The model does not write the card payload.** It returns the flat figure fields in §2; the server composes the card from them with the fixed mapping in §2. Asking a model for the nested entity schema would lose figures to validation errors for no gain. The author edits the card in the adoption body as usual.

## Scope

### 1. Roster (design §5 part 4)

Context assembly gains the **roster**, sent only to tools that declare `roster: true` in the registry (`enrich_cast` now, `guide` later): one line per live character and faction — name, kind, aliases, the first 120 characters of the summary — up to 300 lines, in the cached prefix after the cast. Recorded in the manifest as entity ids with revisions.

### 2. Tool

| Code | Anchor | Input | Items | `max_tokens` |
| --- | --- | --- | --- | --- |
| `enrich_cast` | span or `{}` | `{note? (≤ 2 000): what the author feels is missing}` | 1 gap reading + 3–5 figures | 16 000 |

Catalogue role `assist`, tier `strong`, `rules: "all"`, `roster: true`, with `_options.md`.

Figure content returned by the model: `name`, `kind` (`character` / `faction`), `who`, `wants`, `own_logic`, `methods`, `line`, `not_a_mask`, `ties` (a list of `{name, how}`), `enters_at` (a node id from the outline map, or null), `scale` (`one_arc` / `recurring`), and the option fields every option has (`title`, `flavour`, `nodes`, `holds_because`, `draws_on`, `does`, `sets_up`, `costs`, `conflicts_with`). All text fields use the shared text type, at most 2 000 characters; `name` at most 200.

Server-side handling:
- `enters_at` is validated against the manifest's map and set to null if unknown.
- `ties[].name` is matched to cards as entity names are in nodes (exact name, then alias, unambiguous only).
- A figure whose `name` equals an existing card's name or alias in the project (case-insensitively) is dropped (`partial`).
- **The card is composed by the server** and stored in the item content as `cards: [card]`:

| Card field | `character` | `faction` |
| --- | --- | --- |
| `kind`, `name` | from the figure | from the figure |
| `summary` | `who` | `who` |
| `data` | `persona.role` = `who`; `persona.goals` = `wants`; `persona.temperament` = `methods` and `line`, on two lines; `persona.background` = `own_logic`; `relations` = one entry per matched tie: `{entity_id, label: how}` | `description` = `who`, then `wants`, then `own_logic`, on separate lines; `practice` = `methods` and `line`, on two lines |

  Fields that would exceed a card limit are cut at the limit. `not_a_mask`, unmatched ties, `enters_at` and `scale` stay in the item for the author to read; they are not card content. `true_self` is left empty: what a figure hides is the author's to decide.
- The side-line nodes' `entity_names` may include the figure's own `name`; on adoption the client refers to the new card as `new:0`, and the server pre-fills that reference in the stored item where the name matches.
- Whether all figures oppose the same person is not checked by the server.

### 3. Prompt (architect's wording — use as written)

`server/app/prompts/enrich_cast.md`, `version: 2` (v2, 2026-12-07: side-line nodes name the new figure, and may name anyone in ROSTER; v1 let the shared options text exclude both, so the side line was not linked to the new card). The system prompt is `_frame.md` + this file + `_options.md`. The frame names the material blocks; add `ROSTER` to that list in `_frame.md` (bump its version).

```
The author feels the world of this story is thin: there are the leads, and around them, masks.
ROSTER lists every person and every group that exists so far. CAST gives some of them in full.
AUTHOR TEXT may say what the author feels is missing.

First, one answer item: in a few lines, what the present cast lacks. Look at which kinds of
people are absent, by what they want, where their power comes from, how they make a living,
their generation, their region, and where they stand in the main conflict, including those who
refuse to stand anywhere. Say what is missing, not what is there.

Then three to five figures, people or groups, that fill those gaps and answer the author.
For each:
- name, and kind: "character" or "faction". The name must suit the period and place of the
  story and must not repeat or resemble a name in ROSTER.
- who: who they are and where they stand in this world.
- wants: what they are after, for themselves. "To oppose the hero" is not a want.
- own_logic: why, from where they stand, they are right. Write it so that a reader could almost
  agree.
- methods: how they go about it. line: what they will not do, and why not.
- not_a_mask: the stock figure this could have been, and the particular thing that makes it not
  that.
- ties: the existing characters or groups they pull on, by exact name, and how: a debt, a
  kinship, a rivalry, a shared past, a trade.
- enters_at: the id of the outline node where they first matter, taken from OUTLINE; null if
  the outline does not reach that far yet.
- scale: "one_arc" if they belong to one stretch of the story, "recurring" if they return.
- nodes: a short side line they drive, two to four nodes. In sets_up, name the node of the main
  line where it crosses. In each node's entity_names, give this figure's own name, exactly as in
  name, wherever they take part. Where the instructions that follow say to use names from CAST,
  for this task that means names from CAST or ROSTER, and this figure's own name.
Make the figures different from one another in what they want and in how they act. Do not make
them all opponents of the same person, and do not make them all opponents: some should want
something that merely gets in the way, and some should be useful at a price.
A figure earns a place by changing what the leads can do. If taking them out would change
nothing in the outline, they are decoration.
```

Output format, appended: `Return only a JSON object with an items array: first one element with kind "answer" and content {text}; then the figures, each with kind "option" and content holding title, flavour ("expected" or "surprise"), name, kind, who, wants, own_logic, methods, line, not_a_mask, ties (an array of {name, how}), enters_at (a node id or null), scale, a nodes array, string holds_because and costs fields, and arrays of strings for draws_on, does, sets_up and conflicts_with.`

### 4. Adoption

Task 012 adoption with `cards: [the figure's card, edited or not]` and the side-line nodes; with `{}` anchor per confirmation 2 (extend `create_tree` / adoption so that a list of nodes can be created unplaced; unplaced nodes cannot nest, so children in the body are refused with a field error when the anchor is `{}`). The card and the nodes are created in one transaction (already supported).

## Tests required

Fake adapter, both engines:
- Roster present only for `enrich_cast`; 300-line cap; manifest lists roster entities.
- Valid run: one gap item first, 3–5 figures with all fields; a figure duplicating an existing card name or alias dropped → `partial`; unknown `enters_at` becomes null.
- Card composition: the mapping table above for a character and for a faction, including matched ties becoming relations, unmatched ties staying in the item, over-long fields cut at the card limit, and the composed card passing entity validation.
- The prompt file's text equals §3; `_frame.md` names `ROSTER` and its new version is in the manifest.
- Adoption creates the card and the nodes together; `new:0` references resolve; `{}` anchor gives unplaced nodes; span anchor writes at the span.
- Works on a project with two nodes and nothing else.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- The author can ask for people who are not masks and adopt one as a card with its side line.
- No migration. CI green on both databases. Then the owner runs the trial (design §15).

## Out of scope

Other tools, the frontend.
