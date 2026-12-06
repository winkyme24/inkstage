# Task 014 — `enrich_cast`

> 中文摘要：丰富人物。作者觉得世界里除了主角都是面具，这个工具先读出现有阵容缺什么（什么样的人、动机、力量来源、代际、谋生方式），再提出 3–5 个人物：各有自己想要的东西、站在自己立场上是对的、有不做的事、说明本来可能是什么套路人物以及为什么不是、跟已有的人和门派怎么连、从脉络哪里进场、带一小段支线节点。采纳一个人物时，人物卡和支线节点一起写进去。提示词由架构师定稿。依据 `docs/design/outline-and-assist.md` 第 4、5、6、13 节和第 16 节第 4 步。

**Prerequisite:** Task 013 merged. **Read `docs/design/outline-and-assist.md` (§4 `enrich_cast`, §5 part 4 "roster", §6, §13 `enrich_cast`) and the Task 011–013 code first.**

**Review:** coordinator review, then architect final review; the architect reviews the prompt.

> **Architect to confirm before dispatch** (coordinator's proposed reading in brackets), and to write the prompt into §3:
> 1. The "gap reading" item has no kind in §7. [Use kind `answer` (content `{text}`), position 1, states `open` / `dismissed`.]
> 2. With the whole-outline anchor `{}`, where are a figure's side-line nodes written on adoption? [Each figure names `enters_at` (a node id from the outline). On adoption with `{}`, the side-line nodes are created as **unplaced** nodes (the author places them, or runs `arrange` later), and the card is created. With a span anchor, they are written at the span as for `bridge`.]
> 3. Figures are options that propose a card. [Item kind `option`, content adds `card` (an entity create payload of kind `character`, or `faction` when the figure is a group) and the figure fields; adoption sends it as `cards[0]` and the side-line nodes may reference it as `new:0`.]

## Scope

### 1. Roster (design §5 part 4)

Context assembly gains the **roster**, sent only to tools that declare `roster: true` in the registry (`enrich_cast` now, `guide` later): one line per live character and faction — name, kind, aliases, the first 120 characters of the summary — up to 300 lines, in the cached prefix after the cast. Recorded in the manifest as entity ids with revisions.

### 2. Tool

| Code | Anchor | Input | Items | `max_tokens` |
| --- | --- | --- | --- | --- |
| `enrich_cast` | span or `{}` | `{note? (≤ 2 000): what the author feels is missing}` | 1 gap reading + 3–5 figures | 16 000 |

Catalogue role `assist`, tier `strong`, `rules: "all"`, `roster: true`, with `_options.md`.

Figure content (per design §4): `who`, `wants`, `own_logic`, `methods`, `line`, `not_a_mask`, `ties` (names; matched to cards like entity names in nodes), `enters_at` (node id; validated against the manifest's map, dropped to null if unknown), `scale` (`one_arc` / `recurring`), `card` (per confirmation 3), and `nodes` (the side line, D3 option fields as for every option).

Server-side checks: a figure whose `card.name` equals an existing card name or alias in the project is dropped (`partial`) — "do not copy an existing card"; all figures opposing the same single character is not checked by the server.

### 3. Prompt (architect's wording)

`server/app/prompts/enrich_cast.md`, `version: 1`:
```
(architect to write)
```
followed by the JSON output format.

### 4. Adoption

Task 012 adoption with `cards: [the figure's card, edited or not]` and the side-line nodes; with `{}` anchor per confirmation 2. The card and the nodes are created in one transaction (already supported).

## Tests required

Fake adapter, both engines:
- Roster present only for `enrich_cast`; 300-line cap; manifest lists roster entities.
- Valid run: one gap item first, 3–5 figures with all fields; a figure duplicating an existing card name or alias dropped → `partial`; unknown `enters_at` becomes null.
- Adoption creates the card and the nodes together; `new:0` references resolve; `{}` anchor gives unplaced nodes; span anchor writes at the span.
- Works on a project with two nodes and nothing else.
- No content in logs at DEBUG; locale keys in both languages.

## Acceptance criteria

- The author can ask for people who are not masks and adopt one as a card with its side line.
- No migration. CI green on both databases. Then the owner runs the trial (design §15).

## Out of scope

Other tools, the frontend.
