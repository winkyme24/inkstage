# Story layer — data design

> 中文摘要：故事层的数据设计，决定人物卡、世界观、场景、知情账、伏笔、吃书分析这些功能的表结构。核心决定有六条：
> 1. **"事实"是有编号的独立记录**，用一句自然语言陈述，带真假（真 / 假 / 未定）。谎言就是一条"假"的事实。只有被别的东西指向时才建事实，不把每句话都拆成事实。
> 2. **故事时间只用"先后顺序"来算**，日期和年号只是显示用的标签。不上场的事（前史、幕后发生的事、消息传开）记成"幕后场景"，和正式场景排在同一条时间线上。
> 3. **谁知道什么，是沿故事时间"算出来"的，不是存出来的**。每场戏只记"谁在这里对哪条事实的认知变了"，要看某人在某一场知道什么，就把之前的变化按顺序叠起来。所以先写后面、再补前面，后面的认知会自动跟着变。
> 4. **欠的债和吃书的影响范围都是查出来的，不另存清单**。每场戏记录它依赖哪些事实和设定、当时看到的是第几版；设定一改版本号就变，凡是还停在旧版本的引用就是"受影响的地方"。作者可以对任何一处选择"不追究"。
> 5. **场景的每个版本都不可改**，改就是新版本；定稿就是指定其中一个版本为正史。认知变化和依赖关系跟着版本走，所以换一个版本定稿不会留下脏数据。
> 6. **人物、地点、势力、器物、设定条目放在同一张表里**，不同题材的差异放在可扩展的字段里。
>
> 2026-12-06 与项目所有者确认后的补充：一个项目只有一条时间线，时间循环和失忆按"认知被遮蔽"处理；同时发生的场景可以标成一组；章节、集、幕是各产出形态自己的分组，默认一场戏就是一节；定稿就是并入正史并且记账，没想好的戏留在草稿；动手做场景相关的表之前先做一次抽取实验，做法见第 8 节。
>
> 2026-12-13 架构师的两条裁定（第 11 节）：**最小写作工作台可以先于抽取实验建场景表**，但只建"场景"和"场景版本"，不碰事实和知情账，也不出现"定稿进正史"这个状态；作者选定的那一版正文单独记一个指针。抽取实验改为把守事实、依赖、知情、伏笔这几张表。**大纲节点和场景是多对多**：一场戏可以落实几个节点，一个节点也可以由几场戏写出来，用一张关联表记录。
>
> 2026-12-14 所有者决定后的裁定（第 12 节）：**账本由作者亲手记，做在公开核心里**；"谁知道什么"、欠的债、吃书的影响范围，都是从作者记下的内容里查出来的，也在核心。**让模型自动提出记账内容（抽取）、自动核对正文与账本、AI 演员**属于私有扩展，不在这个仓库里做。表结构不变。抽取实验不再把守这几张表，改为把守扩展里的自动抽取。

Status: **approved** (PR #4, merged 2026-12-06, after the owner's review of that day). Author: architect. Amended on 2026-12-13 by section 11; the minimal workbench that section allows is designed in `scene-workbench.md`. Amended on 2026-12-14 by section 12: the ledger is kept by hand in the core, and extraction, automatic checks and actors are extensions. **Amended on 2026-12-19:** the owner decided that every feature one writer can use is core, so extraction, automatic checks, actors and the model's judgement of stale references are core as well (`extension-points.md` section 1.1); where section 12 says "extension, not built in this repository", read "core, planned, after the ledger kept by hand". Built so far: step 1 of section 9 (`entities`, `entity_revisions`, project settings and rules, `ideas`). No scene, fact or knowledge table exists yet.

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
- **One timeline per project**, ordered as the story world lives through it. A time loop does not need a second timeline: the second pass through the same day simply comes later on the line. What changes in a loop or after amnesia is *who still remembers*, and that is handled as masked knowledge (D3).
- **Simultaneous scenes** still get distinct positions, in any order, and share a `parallel_key`. This is safe because knowledge only moves through explicit events: a character in one scene cannot learn what happened in the other unless some event says so. The key adds two rules: a character may be in the cast of only one scene of the group (a warning otherwise), and a fact made public in one scene of the group is presumed known only *after* the whole group. A long event that overlaps others (a siege lasting days) is split into several scenes.

Things that happen but are never written as a scene — backstory, events between scenes, news spreading — are **off-screen scenes** on the same timeline. So every change to the world or to someone's knowledge is attached to exactly one scene row, and position lives in exactly one table.

`narrative_pos` is the separate order in which the reader meets the scenes (flashbacks differ from `story_pos`). Chapters and volumes belong to the novel output module, not here.

The author's **outline** (`outline-and-assist.md`) is the plan that comes before scenes: a tree of nodes in the author's own order. A scene refers to the outline node or nodes it realises (section 11); the two stay separate tables.

### D3. Knowledge is derived by folding events along story order
We store **knowledge events**: "in this scene, this character's stance on this fact became X, because Y". We do not store "what A knows now".

What A knows at scene S = A's knowledge events in canon scenes with `story_pos ≤ S.story_pos`, in order, last one per fact wins.

- Writing scene 33 after scene 40 changes what everyone knows in scene 40 automatically. There is no snapshot to repair.
- The knowledge table (characters × tracked facts at a chosen moment) is the same query.
- Cost is small: one indexed query per character, a few thousand rows at most. Cache only if measurements say so.

Stance is one of `knows`, `suspects`, `disbelieves`, `unaware`. No event at all also means unaware. No numeric confidence: nobody can calibrate it and no check needs it.

**Forgetting is masking, not deletion.** Amnesia is an `unaware` event (via `forgot`) on the facts lost; recovery is a later `knows` event (via `recalled`). For a wholesale reset — a time loop where everyone but the protagonist forgets, or a character losing years of memory — a scene carries a `reset`: from this scene on, the listed characters' events since a given earlier scene are ignored by the fold, until an explicit recovery. The events themselves stay, so the author and the re-reading check can still see what was once known.

### D4. Debts and retcon impact are queries over references
Each scene version records **references** to the facts and entities it relies on, with the revision it saw.

- **Staleness:** entities and facts carry a `revision` counter. A reference whose `seen_revision` is older than the target's current revision is stale. Detecting impact is therefore a cheap, deterministic query; the model is only asked to judge each stale reference and propose fixes.
- **Debt:** a reference of role `requires` whose fact is not established by any canon scene at an earlier `story_pos` (or, for a knowledge precondition, the character does not hold that stance by then).
- **Waiver:** the author may mark any reference `waived` — "I know, leave it". Waived references are never raised again. This is the mechanism behind "logic serves drama".

No separate debts table and no separate impact list: both would be copies that drift.

### D5. Scene versions are immutable; canon is a pointer
Every generated, edited, mixed or imported take is a new `scene_versions` row. Finalising sets `scenes.canon_version_id`. References and knowledge events belong to a **version**, so choosing a different version as canon swaps them cleanly, and nothing is lost.

Scene status has exactly three meanings:
- `idea` — a placeholder; may have no position yet.
- `draft` — written, in one or more versions, but **not part of canon**: it contributes nothing to anyone's knowledge and establishes nothing. A scene that is finished as text but not yet decided as story stays here.
- `final` — merged into canon, with its bookkeeping confirmed (section 6).

Any view or check can be run "including drafts" to preview what canon would look like; this never changes stored data.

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
| parallel_key | nullable; scenes sharing a value happen at the same time (D2) |
| reset (JSON) | nullable; `{since_scene_id, characters: [...] or "all_except": [...], world: bool}` (D3). `world: true` also ends every `state` fact started in the span |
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

Editing a version creates a new row. Its text, origin, parents and manifest are immutable. Erasure empties its text and manifest and keeps the row; the author's separate note remains editable until erasure. See [the scene workbench](scene-workbench.md), D5.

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
| stance | `knows` / `suspects` / `disbelieves` / `unaware` |
| via | `witnessed` / `told` / `inferred` / `deceived` / `forgot` / `recalled` |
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
The idea pool: text, tags (JSON), verification (JSON: the period reviewer's verdict and basis; stored as `check` until the migration in `outline-and-assist.md` renames it), placed_scene_id (nullable), status (`loose` / `placed` / `discarded`).

### Project settings
`projects` gains `settings` (JSON, validated): theme statement, genres, target form, default rigour levels. Project-wide waivers ("do not question how high they can leap") live in `project_rules`: text, applies_to (check name, nullable), created_at.

## 4. How the hard cases work

**A lie.** F1 "Ding killed the old master" (`true`). F2 "Bing killed the old master" (`false`). In scene 12 Jia tells Yi it was Bing: knowledge event (Yi, F2, `knows`, `deceived`, from Jia). Yi's actor in scene 15 receives F2 as something Yi knows, and never sees F1. If the scene 15 text has Yi act on F1, the information reviewer finds no event giving Yi F1: over-knowledge.

**Writing the climax first.** Scene 40 is written when scenes 20–39 do not exist. Its confirmed references include `requires` (Yi, `knows`, F1). No canon scene before 40 gives Yi that: a debt, shown on scene 40 and in the outline gap before it. Later, scene 33 is finalised with Yi learning F1. The debt query now returns nothing for it, and Yi's knowledge in every scene from 33 on includes F1 without touching those scenes.

**A retcon.** The author decides it was Wu, not Ding. F1's statement changes, revision 1 → 2. Every confirmed reference and knowledge event with `seen_revision = 1` is stale: scenes 3, 12, 33 and 40 are listed. For each, the author picks: change the earlier scene, change this scene, **reconcile in-story** (the writer role proposes a new fact and scene that explain the contradiction), or waive. Confirming a reference again sets `seen_revision = 2`.

**A twist decided late.** At scene 50 the author decides Ji was Ding's daughter all along. New fact F9 (`true`, tracked), `reveals` reference on scene 50. Every canon scene with Ji in the cast and `narrative_pos` before scene 50's is queued for the double reading: as a reader who lacks F9, and as one who has it.

**A flashback.** A scene with a low `story_pos` and a high `narrative_pos`. Characters' knowledge follows `story_pos`; what the reader has been shown follows `narrative_pos` and `reveals` references.

**News spreads.** An off-screen scene "word of the defeat reaches the capital" sets `public_from_scene_id` on the fact. From there every character is presumed to know it; a character cut off from news gets an explicit event (or none is needed if they are simply absent from later scenes).

**Two things at once.** While the duel happens at the ford (scene 21), the letter is forged in the capital (scene 22). Both carry `parallel_key = "p7"`. Nobody at the ford knows about the letter, because no event gives it to them; the duel's outcome, made public in 21, is presumed known in the capital only from scene 23.

**A time loop.** The day restarts at scene 30. Scene 30 carries `reset = {since_scene_id: 18, all_except: [protagonist], world: true}`. From 30 on, the protagonist's knowledge still includes everything learned in 18–29; everyone else's does not; the people who died in the first pass are alive again. The over-knowledge check now catches a side character "remembering" the first pass.

**Amnesia.** A blow to the head in scene 14: `unaware` events (via `forgot`) on the facts lost, or a `reset` naming that one character. In scene 44 a `knows` event via `recalled` brings one of them back.

**An imported manuscript.** Each chapter or passage becomes a `staged` scene with one `prose` version of origin `imported`, status `draft`. Extraction proposes entities, facts, references and knowledge events; the author confirms them scene by scene or accepts a whole batch, and each confirmed scene becomes `final`. Tools that do not need the ledger (storyboard from a script, style notes) work on drafts.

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

Finalising always includes step 3. It must stay light: one screen, proposals pre-filled, "accept all" available, a target of a couple of minutes per scene. A scene whose story the author has not settled stays a `draft`, however polished its text.

Un-finalising clears `canon_version_id`; the version and its rows stay.

## 7. Risks

- **Extraction quality is unknown.** Everything in D3 and D4 depends on the model proposing mostly right references and knowledge events, cheaply. If the author must correct most of them, the ledger will be abandoned. See the experiment below.
- **Fact sprawl.** Mitigation: on-demand creation, `tracked` flag, merging duplicates in the confirmation checklist.
- **Position renumbering under concurrent edits.** Single-user per project for now; renumber inside one transaction.
- **JSON `data` drift.** Every JSON field is validated by a versioned Pydantic model; migrations upgrade old `schema_version`s explicitly.

## 8. Experiment before building the ledger

Purpose: find out whether a model can propose a scene's bookkeeping well enough that confirming it is quick. Do this before any task creates `facts`, `scene_refs`, `knowledge_events` or `threads`, and before any code can set a scene to `final`. (Until 2026-12-13 this sentence also named `scenes`; section 11 says why that changed and on what conditions.) It needs no code and does not wait for Task 004: it runs in an ordinary chat. Only the cost figure waits for the playground.

**Material (the owner's own, never committed):**
- Three consecutive scenes, roughly 800–3000 characters each. Ideally one where someone lies or hides something, one where information changes hands in dialogue, one that is mostly action or emotion.
- A cast list: each name with one line, plus the secrets the author already knows.

**Procedure:**
1. Give the model the prompt in the appendix, the cast list and scene 1. It returns numbered proposals in four lists.
2. Mark every proposal: **keep** (correct as written), **edit** (right idea, wrong detail), **drop** (wrong or not worth tracking). Then write down anything important it **missed**.
3. Repeat for scenes 2 and 3, each time passing the kept and edited facts from earlier scenes, so that re-use of existing facts is tested.
4. Ask one control question: "What does <character> know at the start of scene 3, and what do they wrongly believe?" Compare the answer derived from the confirmed lists with the author's own.
5. Time step 2 for each scene.

**Record** (a small table per scene): proposals, kept, edited, dropped, missed, minutes spent.

**Reading the result.** These thresholds are a starting judgement, not a measured standard:
- *Go as designed:* about 70% or more kept unchanged, at most two important misses per scene, a few minutes per scene, and the control question answered correctly.
- *Adjust the prompt and repeat once:* results close to that.
- *Change the approach:* the author rewrites most proposals or finds the marking tedious. Then keep D1, D2, D5 and D6, and make references and knowledge events author-initiated: the author marks what matters and the model only assists. The tables stay the same; the workbench changes.

The coordinator can run the session; the result table (numbers only, no manuscript text) goes into the PR or issue that cuts the first ledger task.

## 9. Build order

The tables are independent enough to arrive with the features that need them:

1. `entities`, `entity_revisions`, project `settings`, `ideas` — enough for character cards, world entries, the idea pool and single-question help (roadmap phase 1). No dependency on the experiment.
2. `scenes`, `scene_cast`, `scene_versions`, and the link from scenes to outline nodes — the workbench shell. May be built before the experiment, within the limits of section 11.
3. `facts`, `fact_subjects`, `fact_revisions`, `scene_refs` — debts, retcon impact. Steps 3 to 5 wait for the experiment.
4. `knowledge_events` — per-character knowledge and the information checks.
5. `threads`, `thread_links` — foreshadowing ledger.

Each step is one or two tasks. All these tables are owned tables and go into the isolation suite.

## 10. Decisions confirmed by the owner (2026-12-06)

1. **One timeline per project.** Loops and amnesia are masked knowledge (D3); simultaneous scenes use `parallel_key` (D2).
2. **Grouping belongs to each output form.** Chapters, episodes and acts are the same idea: an ordered grouping of scenes for one form. The story layer keeps only the reading order. Every output module uses one shared grouping structure, and its default is one scene per section, so a chapter or a screenplay scene is simply "that scene" until the author groups differently. The same story can be cut into novel chapters and into episodes without conflict.
3. **Four stances, no numeric confidence**: `knows`, `suspects`, `disbelieves`, and `unaware` for forgetting.
4. **Final means in canon, with bookkeeping.** There is no "final but unindexed" state; undecided scenes stay drafts.
5. **The extraction experiment** runs as described in section 8.

## 11. Rulings of 2026-12-13 (architect)

Made after a review of the architecture by three models and the owner's decision to build a minimal writing workbench before anything else in this layer.

### 11.1 A minimal workbench may be built before the experiment

**Ruling: yes, for `scenes`, `scene_cast` and `scene_versions` only.** The experiment keeps its place in front of `facts`, `scene_refs`, `knowledge_events` and `threads`.

Why this is safe. Section 8 was written to protect the part of this design that depends on a model proposing bookkeeping: D3 and D4. It says itself what happens if the experiment fails: D1, D2, D5 and D6 are kept and the tables stay the same; only the way the ledger is filled changes. So no result of the experiment changes `scenes` or `scene_versions`. Making the workbench wait for it would buy nothing, and the workbench is what produces real scenes to run the experiment on.

Finishing the experiment before any scene table was considered and not taken, for the reason above. The concern behind it is met by the conditions below.

Conditions, binding on the scene-workbench design and on every task cut from it:

1. **No ledger.** The minimal workbench creates no fact, reference, knowledge event or thread, and runs no extraction. Nothing in it claims to check knowledge, debts or consistency.
2. **No canon.** Decision 4 of section 10 stands: `final` means in canon, with bookkeeping. The bookkeeping does not exist yet, so no code path sets `status = final` or `canon_version_id`. Scenes are `idea` or `draft`.
3. **"Finished as text" is its own pointer.** The author's choice of the version that is the scene's text is stored in a separate nullable column on `scenes` (working name `chosen_version_id`), not in `canon_version_id`. Its foreign key carries the scene as well as the owner, `(chosen_version_id, id, owner_id, project_id) → scene_versions (id, scene_id, owner_id, project_id)`, so that it cannot point at another scene's version. Text outputs (novel, screenplay) read the chosen version of draft scenes; section 4 already lets tools that need no ledger work on drafts. When finalising arrives it starts from the chosen version. Whether the two pointers later become one is for the scene-workbench design to say.
4. **Versions are immutable from the first row** (D5), and carry `manifest` and `action_id` from the start, so that versions written now can be given their bookkeeping later.
5. **Only the columns in use.** Columns that serve the ledger alone (`reset`, `parallel_key`, `story_day`) arrive by add-column migrations with the features that need them.
6. **The scene-workbench design settles, before any table task:** how an immutable version is reconciled with the author's right to erase their text (compare the erasure of assist runs); which order the minimal workbench shows (`story_pos`, `narrative_pos` or both); what a single generation call costs. The backlog's requirement to measure one real scene's cost applies to the multi-call AI crew, which is not part of the minimal workbench.
7. **Scenes travel with the project.** The first task that creates these tables also puts scenes, their versions and their links to outline nodes into the bundle, export and import. An alternative plot line is made by export and import, and would otherwise lose the written text.
8. **The experiment is still run**, on real scenes, while the workbench is built and tried. Its result table goes into the PR that cuts the first ledger task, as section 8 says.

### 11.2 Outline nodes and scenes: many-to-many

The alternative considered was one node to many scenes: a single column on `scenes`. Until now this document and `outline-and-assist.md` D1 each said, in passing, that a scene refers to "the node" it realises. Neither listed that as a decision, and neither had examined the question.

**Ruling: many-to-many, stored as a link table.** The documents decide it, by cases they already contain:

- **An imported manuscript** (section 4): each chapter or passage becomes one scene. An outline node is one event or turn (`outline-and-assist.md`, `import_outline`). A passage routinely holds several. With one node per scene, imported scenes could not be tied to the outline without first being cut to its grain.
- **A way through that does several jobs at once** is what the outline tools are told to prefer (`outline-and-assist.md` D3), and `enrich_cast` proposes side lines that cross the main line. A scene where a main-line node and a side-line node both happen is the intended result, not an exception. The tree cannot stand in for the second link, because the two nodes sit in different branches.
- **One node, several scenes** is not disputed: a coarse node is written as more than one scene.

It is also the cheaper mistake. If real use shows that authors almost always link one node, a link table has cost one small table. If a single column had been chosen and real use needed more, the cost would be a data migration, a change to the public API and a rebuilt screen, after authors have worked around it by bending their outlines.

What is fixed here; the rest belongs to the scene-workbench design:

- An owned project-child table (working name `scene_nodes`): `scene_id`, `node_id`, with composite foreign keys to `scenes` and to `outline_nodes` that carry `owner_id` and `project_id`, and `UNIQUE (scene_id, node_id)`. It goes into the isolation suite.
- The link belongs to the **scene**, not to a version: which nodes a scene realises is part of its plan. Changing the links raises `scenes.revision`.
- A link to a deleted node reads as missing. No link is required: a scene may realise no node.
- The API gives a scene its `outline_node_ids` as a list from the first version, and lets the outline say which nodes have scenes.
- Whether a node has changed since a version was written is read from that version's `manifest` (D4), not from the link.

To confirm in the trial, as a number and not as a gate: how many scenes link more than one node, and how many nodes have more than one scene.

## 12. Rulings of 2026-12-14 (architect)

Made after the owner's decision that Inkstage is open core (`extension-points.md` sections 1 and 9): the story ledger kept by hand is core; automatic checking is an extension.

**What is core.** The tables of section 3 as designed, and the author's own entry and confirmation of facts, references, knowledge events and threads. The folds and queries of D3 and D4 (what a character knows at a scene, debts, stale references, waivers) are deterministic reads of what the author recorded, so they are core too. `final`, canon and section 6 become core with them; in section 6 the author fills the checklist, and step 2 (proposals) happens only where an extension supplies them.

**What is an extension, and is not built in this repository.**
- Extraction: a model proposing a scene's bookkeeping (section 6 step 2, the appendix prompt).
- Automatic checks of text against the ledger and the cards (the reviews named in section 1, items 1 and 5).
- Actors (section 5). Section 5 stays as the statement of what the ledger must be able to supply to one.
- The model judging stale references and proposing fixes or an in-story reconciliation (D4, section 4 "A retcon"). The list of stale references itself is core.

**What this changes in the sections above.**
- The tables do not change. Section 8 already said that they stay the same when references and knowledge events are author-initiated; that is now the core's way of working, not the fallback. `origin = extracted` and `state = proposed` stay in the schema for rows an extension proposes. An extension writes them only through a core service, which is designed with the ledger (`extension-points.md` section 7, rule 4).
- **The experiment of section 8 no longer gates the tables.** It decides whether and how extraction is built, which is the extension's question, and its result table goes to that design. It is still worth running before the manual screens are designed: the minutes per scene it measures say how light manual entry has to be.
- Section 9, steps 3 to 5, wait for a design of manual entry instead of for the experiment. Section 11.1, conditions 1 and 2, bind the minimal workbench as before.
- The risk named first in section 7 changes shape: with no proposals the author does all the marking. The design of manual entry must keep it to what the author chooses to track, and must be tried on a real story before the tables are frozen.

## Appendix — draft extraction prompt for the experiment

Written in English; the model is told to answer in the manuscript's language. Refine it during the experiment and keep the final wording for the task that implements extraction.

```
You are the continuity keeper for a work of fiction. Read the scene and propose its bookkeeping.
Answer in the language of the scene. Be selective: propose only what a later scene could
plausibly depend on or contradict. Do not invent anything the text does not support.

You are given:
- CAST: the characters, each with a one-line description and any secrets the author has stated.
- KNOWN FACTS: numbered facts already confirmed from earlier scenes (may be empty).
- SCENE: the text.

Return four numbered lists.

A. FACTS — new facts this scene establishes, one sentence each.
   For each: kind (event / state / rule); truth (true / false / open — "false" for a lie or a
   mistaken claim made in the scene); whether it is a secret worth tracking (yes / no).
   If a fact is already in KNOWN FACTS, reuse its number instead of creating a new one.

B. KNOWLEDGE CHANGES — who comes to hold what, in order.
   For each: character; fact (number from KNOWN FACTS or from list A); stance after
   (knows / suspects / disbelieves / unaware); how (witnessed / told / inferred / deceived /
   forgot / recalled); from whom, if anyone.
   Include characters who are deceived. Include only characters present or explicitly reached.

C. REQUIREMENTS — what must already be true or already known for this scene to make sense,
   that the scene itself does not establish.
   For each: the fact (number, or a new sentence), and, if it is about knowledge,
   which character must hold which stance.

D. THREADS — anything planted for the reader (foreshadowing, a clue, an open question),
   and anything paid off. For each: plant / hint / payoff, and one line describing it.

Finally, one line: anything in the scene that seems to contradict KNOWN FACTS.
```
