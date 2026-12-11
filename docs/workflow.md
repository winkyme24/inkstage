# Workflow — who does what

> 中文摘要：三个角色的分工。架构师（Claude Fable）负责设计文档、硬规则、大模块的拆解、模型提示词的措辞，以及**地基类 PR 的终审**；协调者（Claude Opus）负责拆任务、给 Codex 派活、审核每一个 PR 和日常工作；实现者（Codex）按任务文件写代码。哪些 PR 要终审、哪些只需协调者审，见规则 2 的表。等地基全部合并、所有模块的设计都获批之后，终审取消，由所有者改这份文件。原则是：越难反悔的决定越往上交，越具体可验证的事越往下放。先有设计，再有任务。

Inkstage is built by one human owner and three AI roles. This file says which role does what, so that each session can start from the repository alone, without earlier conversations.

The principle: **the harder a decision is to undo, the higher it goes; the more concrete and checkable a piece of work is, the lower it goes.**

## Roles

| | Architect (Claude Fable) | Coordinator (Claude Opus) | Implementer (Codex) |
| --- | --- | --- | --- |
| Does | Design documents (story layer, knowledge system, scene workbench); changes to the rules in `AGENTS.md`; how a large module is cut into steps, and the trade-offs between phases; the wording of model prompts; final review of foundation PRs (rule 2); licence, security and business-model questions | Turns the backlog into task files; assigns tasks to the implementer and tracks progress; review of every PR, and the only review for ordinary ones (rule 2); docs and copy; day-to-day work with the owner | Writes code and tests for one task file; opens the PR; lists open questions in it |
| Does not | Write routine task files, track progress, or review ordinary PRs | Change hard rules; make structural decisions that have no design document behind them | Go beyond the task's scope; change the tech stack |
| Writes to | `docs/design/`, `AGENTS.md`, the decision sections of `docs/tasks/backlog.md` | `docs/tasks/NNN-*.md`, PR comments, the work sections of `backlog.md` | Code, tests, PR descriptions |

The **owner** decides product direction, approves designs, merges PRs, and is the only one who decides anything about money, licensing or what users are promised.

## Rules

### 1. Design before tasks
A task that adds tables, introduces a mechanism used by more than one module, or touches a hard rule in `AGENTS.md` needs a design in `docs/design/` first. If there is none, the coordinator does not write the task; the owner asks the architect for the design.

Small, self-contained tasks (an endpoint on existing tables, a UI screen, a bug fix, docs) need no design.

### 2. Who reviews what
The coordinator reviews **every** PR against its task file: scope, tests, the rules in `AGENTS.md`, CI on both databases. For most PRs that is the only review: when the coordinator approves, the owner merges. Findings that do not block the merge go into `backlog.md` or the next task file, not into another round.

**Foundation PRs** also get a final review by the architect. A PR is a foundation PR when a mistake in it would be expensive to find later or to undo:

| Goes to the architect | Coordinator only |
| --- | --- |
| A new owned table, or a change to how ownership is scoped | Endpoints and behaviour on existing tables |
| Roles, permissions, the audit log | A new assist tool on the existing runner (prompt, input and output models, checks) |
| Credentials, encryption, outbound URLs, API tokens | Frontend screens after the shell |
| The model layer, routing, metering, money, append-only tables | Hardening batches and follow-ups from earlier reviews |
| A migration that changes or drops existing columns | Bug fixes, docs, copy, locale files |
| The first PR of a new layer that later work copies (frontend shell, deployment) | |
| Anything the coordinator escalates (rule 3) | |

The task file says in its **Review** line which of the two applies; the coordinator sets it from this table when cutting the task.

**Prompts.** The architect writes the wording of every model prompt into the task file before dispatch. The implementer uses it unchanged and the coordinator checks that the file matches the task text. That is the architect's part in a tool task; its code needs no final review.

Applied to the work that is planned today:

| Work | Architect writes | Final review |
| --- | --- | --- |
| Task 014 `enrich_cast`; Task 015 export hardening | (prompt already written) | no |
| Design step 5: `stress_test`, `flesh_out`, `arrange` | prompts | no |
| Design step 6: `guide` | prompt and the genre decision lists | no |
| Design step 7: router `avoid`; `review_logic`, `review_period`, reconcile, `verify_idea` | prompts | **yes** — routing |
| Design step 8: online verification | prompt | **yes** — model layer, new usage unit |
| Story layer: `scenes`, `scene_versions`, `facts`, `scene_refs`, `knowledge_events`, `threads` | scene-workbench design first | **yes** — each task that adds a table |
| Frontend | frontend design (built around the outline) | **yes** for the shell: sign-in, API client, error and locale handling; no for screens |
| Docker and deployment | — | **yes** — keys, exposure, rate limits |
| Admin console API; API tokens | — | **yes** |
| Extension points: loader and surface; `Payer` | `extension-points.md` (approved) | **yes** — both |
| Closed extensions (credits, teams, media outputs) | designs in the private repository | **yes** for credits and for organisations; first media module yes, later ones no |
| Output modules (novel, screenplay, storyboard …) | design first | first module yes, later ones no |

**When the second level ends.** Final review is for building the foundations. When every row marked **yes** above is merged and every module has an approved design in `docs/design/`, the owner removes the architect column from this rule. After that the architect is brought in for new designs, changes to `AGENTS.md`, and escalations.

This rule replaces the per-step "Architect review" notes in `docs/design/outline-and-assist.md` section 16.

### 3. Escalate when unsure, and bring the material
The coordinator stops and escalates to the architect when:
- a task file conflicts with `AGENTS.md`
- a PR needs an exception to a rule in `AGENTS.md`, or a coordinator-only PR turns out to touch something in the left column of rule 2
- a task would force a decision that is expensive to change later (data shape, public API shape, a new dependency or service)
- the same kind of problem has come up in two PRs, which usually means a rule is missing

An escalation carries its own context: the PR link or task file, the question, and the options considered. The architect works from the repository, not from memory of earlier sessions.

### 4. The repository is the source of truth
- Rules: `AGENTS.md`
- Work to do now: `docs/tasks/NNN-*.md`
- Postponed work and decisions already made: `docs/tasks/backlog.md`
- Designs: `docs/design/`

A decision that is only in a chat does not exist. Whoever makes it writes it to one of the places above in the same session.

### 5. Task files
The coordinator writes task files in the shape of the existing ones: a Chinese summary, goal, scope, tests required, acceptance criteria, out of scope. One task is one PR and should be reviewable in one sitting; split anything larger.

## Current sequence

1. Task 014, then the owner's trial with a real outline (`outline-and-assist.md` section 15). The architect revises prompts from the trial results, as new prompt versions.
2. Design steps 5 and 6 (coordinator only), then 7 and 8 (final review).
3. In parallel with 2: the architect writes the frontend design; the shell and Docker follow, so the owner can use the outline on screen.
4. The owner runs the extraction experiment (`story-layer.md` section 8). The architect writes the scene-workbench design from those numbers; the story-layer tables follow.
5. Admin console API and API tokens before the server is opened to other users.
6. Output modules, then the hosted platform's key pool and credits.
