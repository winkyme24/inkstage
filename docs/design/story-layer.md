# Story layer — data design

> 中文摘要：故事层的数据设计，决定人物卡、世界观、场景、知情账、伏笔、吃书分析这些功能的表结构。核心决定有六条：
> 1. **"事实"是有编号的独立记录**，用一句自然语言陈述，带真假（真 / 假 / 未定）。谎言就是一条"假"的事实。只有被别的东西指向时才建事实，不把每句话都拆成事实。
> 2. **故事时间只用"先后顺序"来算**，日期和年号只是显示用的标签。不上场的事（前史、幕后发生的事、消息传开）记成"幕后场景"，和正式场景排在同一条时间线上。
> 3. **谁知道什么，是沿故事时间"算出来"的，不是存出来的**。每场戏只记"谁在这里对哪条事实的认知变了"，要看某人在某一场知道什么，就把之前的变化按顺序叠起来。所以先写后面、再补前面，后面的认知会自动跟着变。
> 4. **欠的债和吃书的影响范围都是查出来的，不另存清单**。每场戏记录它依赖哪些事实和设定、当时看到的是第几版；设定一改版本号就变，凡是还停在旧版本的引用就是"受影响的地方"。作者可以对任何一处选择"不追究"。
> 5. **场景的每个版本都不可改**，改就是新版本；定稿就是指定其中一个版本为正史。认知变化和依赖关系跟着版本走，所以换一个版本定稿不会留下脏数据。
> 6. **人物、地点、势力、器物、设定条目放在同一张表里**，不同题材的差异放在可扩展的字段里。
>
> 文末列了几个需要你拍板的问题，以及动手做表之前建议先做的一个小实验。

Status: **proposed**, awaiting owner approval. Author: architect. Nothing here is implemented; tasks are cut from it after approval.

All examples are invented. No user manuscript content appears in this repository (`AGENTS.md` rule 1).

## 1. What this layer must make possible

From the product plan, in the order they stress the data model:

1. **Per-character knowledge.** An actor is given only what its character knows at that moment, including lies it believes. Reviews catch over-knowledge, unmotivated choices and "providence".
2. **Out-of-order writing.** Scenes are written in any order. A scene written early may rely on things earlier scenes have not established yet ("debts").
3. **Retcons.** When a setting or an earlier event changes, list everything that relied on it, and let the author fix earlier text, fix later text, explain it in-story, or deliberately leave it.
4. **Versions and canon.** A scene is generated in several versions; one becomes canon; the others stay available.
5. **Reveals.** Hidden identities and twists are checked twice: as a first-time reader and as a re-reader.
6. **Any genre, any entry point.** Works for history, cultivation fantasy, mystery; works when the author imports a half-written manuscript and uses a single feature.

Non-goals of this document: prompts, the review panel, the workbench UI, output modules (novel prose, screenplay, storyboard), learning data. They build on this layer and get their own designs.

## 2. Decisions

### D1. A fact is a first-class record
A **fact** is one sentence about the story world that something else needs to point at: a belief, a dependency, a reveal, a waiver.

- Stated in natural language, in the project's writing language. No triples, no ontology. Models read sentences well; a rigid schema would fight every genre.
- Has a truth value: `true`, `false` or `open` (the author has not decided). A lie is a `false` fact that someone believes.
- **Created on demand.** Extraction proposes facts and the author confirms them. A sentence nobody will ever point at is not a fact. This keeps the count in the hundreds for a novel, not tens of thousands.

Rejected: free-text notes per scene (nothing to point at, so no retcon analysis, no knowledge table); a full knowledge graph (expensive to extract, brittle, and unnecessary for the checks we need).

### D2. Story time is an order, not a calendar
Every temporal rule in the system uses one integer per scene, `story_pos`. Dates and era names are display labels.

- Works identically for dated history, invented calendars and stories with no dates.
- `time_label` (free text, e.g. "third year of the reign, spring") is for people and prompts.
- `story_day` (optional integer, days from a project-chosen origin) exists only so a reviewer can check durations such as travel time. Nothing else depends on it.
- **One timeline per project.** Loops and branching timelines are out of scope (see open questions).

Things that happen but are never written as a scene — backstory, events between scenes, news spreading — are **off-screen scenes** on the same timeline. So every change to the world or to someone's knowledge is attached to exactly one scene row, and position lives in exactly one table.

`narrative_pos` is the separate order in which the reader meets the scenes (flashbacks differ from `story_pos`). Chapters and volumes belong to the novel output module, not here.

### D3. Knowledge is derived by folding events along story order
We store **knowledge events**: "in this scene, this character's stance on this fact became X, because Y". We do not store "what A knows now".

What A knows at scene S = A's knowledge events in canon scenes with `story_pos ≤ S.story_pos`, in order, last one per fact wins.

- Writing scene 33 after scene 40 changes what everyone knows in scene 40 automatically. There is no snapshot to repair.
- The knowledge table (characters × tracked facts at a chosen moment) is the same query.
- Cost is small: one indexed query per character, a few thousand rows at most. Cache only if measurements say so.

Stance is one of `knows`, `suspects`, `disbelieves`. No event means unaware. No numeric confidence: nobody can calibrate it and no check needs it.

### D4. Debts and retcon impact are queries over references
Each scene version records **references** to the facts and entities it relies on, with the revision it saw.

- **Staleness:** entities and facts carry a `revision` counter. A reference whose `seen_revision` is older than the target's current revision is stale. Detecting impact is therefore a cheap, deterministic query; the model is only asked to judge each stale reference and propose fixes.
- **Debt:** a reference of role `requires` whose fact is not established by any canon scene at an earlier `story_pos` (or, for a knowledge precondition, the character does not hold that stance by then).
- **Waiver:** the author may mark any reference `waived` — "I know, leave it". Waived references are never raised again. This is the mechanism behind "logic serves drama".

No separate debts table and no separate impact list: both would be copies that drift.

### D5. Scene versions are immutable; canon is a pointer
Every generated, edited, mixed or imported take is a new `scene_versions` row. Finalising sets `scenes.canon_version_id`. References and knowledge events belong to a **version**, so choosing a different version as canon swaps them cleanly, and nothing is lost.

A version's content is either `beats` (the performed scene: ordered turns and actions) or `prose` (text the author wrote or imported). Extraction works on both. This is what lets a half-written manuscript be imported as scenes with prose versions.

### D6. One table for all world entities
Characters, places, factions, items and lore entries share `entities`, with a `kind` and a validated JSON `data` field for kind- and genre-specific parts (a cultivation system's ranks, a mystery's alibi notes). Genre templates add fields without migrations. Every change makes a new revision, kept in a history table.

## 3. Tables

Every table has `id` (UUID), `owner_id`, `project_id`, `created_at`. Tables marked † are soft-deleted (`deleted_at`). All follow `AGENTS.md` rules 3 and 9.

```mermaid
erDiagram
    projects ||--o{ entities : has
    projects ||--o{ facts : has
    projects ||--o{ scenes : has
    scenes ||--o{ scene_cast : "who is present"
    entities ||--o{ scene_cast : ""
    scenes ||--o{ scene_versions : takes
    scene_versions ||--o{ scene_refs : "relies on"
    scene_versions ||--o{ knowledge_events : "changes beliefs"
    facts ||--o{ scene_refs : ""
    entities ||--o{ scene_refs : ""
    facts ||--o{ knowledge_events : ""
    entities ||--o{ knowledge_events : "knower"
    facts ||--o{ fact_subjects : about
    entities ||--o{ fact_subjects : ""
    scenes ||--o{ thread_links : ""
    threads ||--o{ thread_links : ""
```

### `entities` †
| Field | Notes |
| --- | --- |
| kind | `character` / `place` / `faction` / `item` / `lore` |
| name, aliases (JSON list), summary | |
| data (JSON) | validated per kind by a Pydantic model; carries `schema_version` |
| provenance | lore only: `historical` / `extrapolated` / `invented` / `artistic_licence`; plus `sources` (JSON list of citations) |
| secret (bool) | lore that is not common knowledge; default false |
| revision | starts at 1, +1 on every change |

Character `data` has two parts:
- `persona` — how the character presents: role, temperament, stated goals, appearance, voice.
- `true_self` — optional: real identity, real motive, what they hide. Visible only to the author, the writer role and this character's own actor.

The *content* of a secret ("she is the general's daughter") is a fact, so that other characters can come to believe or suspect it. `true_self` is the actor's brief, not the knowledge ledger.

`entity_revisions`: entity_id, revision, snapshot (JSON), note. Append-only.

### `facts` †
| Field | Notes |
| --- | --- |
| statement | one sentence |
| kind | `event` (happened at a moment) / `state` (holds over a span) / `rule` (always true in this world) |
| truth | `true` / `false` / `open` |
| from_scene_id, until_scene_id | nullable; for `event` the scene where it happens, for `state` the scenes that start and end it |
| public_from_scene_id | nullable; from this scene on, everyone is presumed to know it unless they have their own event saying otherwise |
| tracked (bool) | appears in the knowledge table (secrets, lies, identities) |
| revision | +1 when statement, truth or span changes |

`fact_subjects`: fact_id, entity_id — which entities a fact is about, for retrieval.
`fact_revisions`: like `entity_revisions`.

Relationships between characters ("A and B are sworn enemies") are `state` facts. Different characters can hold different beliefs about them.

### `scenes` †
| Field | Notes |
| --- | --- |
| kind | `staged` (to be written) / `offscreen` (happens, never written) |
| title | |
| story_pos | BIGINT, nullable while unplaced |
| narrative_pos | BIGINT, nullable; `offscreen` scenes have none |
| time_label, story_day | display label; optional day count |
| place_id | → entities, nullable |
| status | `idea` / `draft` / `final` |
| brief (JSON) | goal, required beats, intended emotion, rigour overrides; validated |
| canon_version_id | nullable → scene_versions |
| revision | +1 when brief, cast or position changes |

Positions are allocated with gaps (step 2²⁰). Inserting between two scenes takes the midpoint; when a gap is exhausted the project's scenes are renumbered in one transaction. Only this table stores positions, so renumbering touches nothing else. Ties are broken by `id`.

`scene_cast`: scene_id, character_id, note.

An `offscreen` scene has no cast requirement and at most one version, written by the author or proposed by the writer role (a one-line description is enough).

### `scene_versions` (immutable)
| Field | Notes |
| --- | --- |
| scene_id | |
| origin | `generated` / `author` / `mixed` / `imported` |
| parent_ids (JSON list) | versions this was mixed or edited from |
| flavour | `expected` / `surprise` / null |
| format | `beats` / `prose` |
| content (JSON) | beats: ordered `{speaker_id?, kind: line/action/narration, text}`; prose: `{text}` |
| action_id | nullable → actions (cost of producing it) |
| manifest (JSON) | exactly which entity and fact revisions were put in the model context |

Editing a version creates a new row. Versions are never updated or deleted while their scene exists.

### `scene_refs`
What a version relies on or does.

| Field | Notes |
| --- | --- |
| scene_version_id | |
| target_type, target_id | `fact` or `entity` |
| role | `requires` / `establishes` / `ends` / `reveals` (to the reader) / `uses` (entity appears or is relied on) |
| knower_id, stance | optional, with `requires`: "requires that this character holds this stance on the fact" |
| seen_revision | revision of the target when this reference was last confirmed |
| origin | `manifest` (it was in the context) / `extracted` (proposed by the model) / `author` |
| state | `proposed` / `confirmed` / `waived` |

Only `confirmed` and `waived` references of **canon** versions take part in debt and staleness queries.

### `knowledge_events`
| Field | Notes |
| --- | --- |
| scene_version_id | |
| seq | order inside the scene |
| knower_id | → entities (a character) |
| fact_id | |
| stance | `knows` / `suspects` / `disbelieves` |
| via | `witnessed` / `told` / `inferred` / `deceived` |
| from_id | nullable → entities; who told or deceived them |
| seen_revision | of the fact |
| state | `proposed` / `confirmed` |

`via = deceived` with a `false` fact is a lie landing. A character seeing through a lie is two events in one scene: `disbelieves` the false fact, `knows` the true one.

### `threads` † and `thread_links`
Promises made to the reader: foreshadowing, clues, open questions. Kept separate from facts because many are not propositions ("the jade pendant is shown twice").

`threads`: kind (`foreshadow` / `clue` / `suspense`), title, note, fact_id (nullable), planned_payoff_scene_id (nullable), status (`open` / `paid` / `dropped`).
`thread_links`: thread_id, scene_version_id, role (`plant` / `hint` / `payoff`), state (`proposed` / `confirmed`).

`status` is set by the author; a `payoff` link suggests `paid`. Before export, every `open` thread is listed for the author to pay off or drop.

### `ideas` †
The idea pool: text, tags (JSON), check (JSON: the period reviewer's verdict and sources), placed_scene_id (nullable), status (`loose` / `placed` / `discarded`).

### Project settings
`projects` gains `settings` (JSON, validated): theme statement, genres, target form, default rigour levels. Project-wide waivers ("do not question how high they can leap") live in `project_rules`: text, applies_to (check name, nullable), created_at.

## 4. How the hard cases work

**A lie.** F1 "Ding killed the old master" (`true`). F2 "Bing killed the old master" (`false`). In scene 12 Jia tells Yi it was Bing: knowledge event (Yi, F2, `knows`, `deceived`, from Jia). Yi's actor in scene 15 receives F2 as something Yi knows, and never sees F1. If the scene 15 text has Yi act on F1, the information reviewer finds no event giving Yi F1: over-knowledge.

**Writing the climax first.** Scene 40 is written when scenes 20–39 do not exist. Its confirmed references include `requires` (Yi, `knows`, F1). No canon scene before 40 gives Yi that: a debt, shown on scene 40 and in the outline gap before it. Later, scene 33 is finalised with Yi learning F1. The debt query now returns nothing for it, and Yi's knowledge in every scene from 33 on includes F1 without touching those scenes.

**A retcon.** The author decides it was Wu, not Ding. F1's statement changes, revision 1 → 2. Every confirmed reference and knowledge event with `seen_revision = 1` is stale: scenes 3, 12, 33 and 40 are listed. For each, the author picks: change the earlier scene, change this scene, **reconcile in-story** (the writer role proposes a new fact and scene that explain the contradiction), or waive. Confirming a reference again sets `seen_revision = 2`.

**A twist decided late.** At scene 50 the author decides Ji was Ding's daughter all along. New fact F9 (`true`, tracked), `reveals` reference on scene 50. Every canon scene with Ji in the cast and `narrative_pos` before scene 50's is queued for the double reading: as a reader who lacks F9, and as one who has it.

**A flashback.** A scene with a low `story_pos` and a high `narrative_pos`. Characters' knowledge follows `story_pos`; what the reader has been shown follows `narrative_pos` and `reveals` references.

**News spreads.** An off-screen scene "word of the defeat reaches the capital" sets `public_from_scene_id` on the fact. From there every character is presumed to know it; a character cut off from news gets an explicit event (or none is needed if they are simply absent from later scenes).

**An imported manuscript.** Each chapter or passage becomes a `staged` scene with one `prose` version of origin `imported`, status `final`. Extraction proposes entities, facts, references and knowledge events; the author confirms in batches. Until confirmed, checks that need them are skipped and the UI says which.

## 5. What an actor is given

For character C in scene S, the context is assembled from, and recorded in the version's `manifest`:

- C's own card: `persona` and `true_self`.
- Other cast members' `persona` only.
- C's knowledge at S (D3): each fact with stance and source. Facts C is unaware of are absent, including true ones.
- Public lore and public facts; secret lore only if C has a knowledge event for the matching fact.
- The scene's place and the public part of the brief. The brief's goals and required beats go to the writer and director roles, not to actors.

The manifest is what makes "why did the model know that?" answerable afterwards, and it seeds `scene_refs` of origin `manifest`.

## 6. Finalising a scene

1. The author picks a version (or mixes or edits, which makes a new version).
2. Extraction proposes references, knowledge events, new facts and thread links (`state = proposed`).
3. The author confirms, edits or discards them in one checklist. Manifest-seeded references are pre-checked.
4. `canon_version_id` is set, status becomes `final`.
5. Debt and staleness queries re-run for the project.

Steps 2–3 can be skipped ("finalise without bookkeeping"); the scene is canon, the checks that depend on its bookkeeping are skipped, and it is flagged as unindexed. The tool must never hold the manuscript hostage to its own ledger.

Un-finalising clears `canon_version_id`; the version and its rows stay.

## 7. Risks

- **Extraction quality is unknown.** Everything in D3 and D4 depends on the model proposing mostly right references and knowledge events, cheaply. If the author must correct most of them, the ledger will be abandoned. See the experiment below.
- **Fact sprawl.** Mitigation: on-demand creation, `tracked` flag, merging duplicates in the confirmation checklist.
- **Position renumbering under concurrent edits.** Single-user per project for now; renumber inside one transaction.
- **JSON `data` drift.** Every JSON field is validated by a versioned Pydantic model; migrations upgrade old `schema_version`s explicitly.

## 8. Experiment before building scenes

Before any task creates `scenes`, `facts` or `knowledge_events`:

Take two or three scenes (the owner's own, kept outside the repository), run extraction by hand through the playground (Task 004) with a draft prompt, and count: facts proposed, how many the author keeps unchanged, edits or discards; the same for knowledge events. Record cost per scene.

- If most proposals survive with light edits → build as designed.
- If not → keep D1, D2, D5 and D6, and make references and knowledge events author-initiated (the author marks what matters; the model only assists), which changes the workbench but not these tables.

## 9. Build order

The tables are independent enough to arrive with the features that need them:

1. `entities`, `entity_revisions`, project `settings`, `ideas` — enough for character cards, world entries, the idea pool and single-question help (roadmap phase 1). No dependency on the experiment.
2. `scenes`, `scene_cast`, `scene_versions` — the workbench shell.
3. `facts`, `fact_subjects`, `fact_revisions`, `scene_refs` — debts, retcon impact.
4. `knowledge_events` — per-character knowledge and the information checks.
5. `threads`, `thread_links` — foreshadowing ledger.

Each step is one or two tasks. All these tables are owned tables and go into the isolation suite.

## 10. Open questions for the owner

1. **One timeline per project.** Time loops, rebirth with a replayed life, and branching worlds would need several timelines. Proposed: not supported in the first version; a previous life is modelled as backstory. Acceptable?
2. **Chapters live in the novel output module**, not in the story layer; the story layer only knows the reading order of scenes. Acceptable?
3. **Three stances and no numeric confidence** (`knows` / `suspects` / `disbelieves`). Enough for how you think about what characters know?
4. **Finalising without bookkeeping is allowed** (section 6). The alternative is to require the checklist every time, which keeps the ledger complete but slows writing.
5. **The experiment in section 8** needs two or three real scenes from you and about an hour once Task 004 is merged.
