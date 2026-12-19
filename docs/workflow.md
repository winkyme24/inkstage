# Workflow — who does what

> 中文摘要：一位所有者和几个 AI 角色的分工。架构师（Claude Fable 5.2）负责设计文档、硬规则、大模块的拆解、模型提示词的措辞，以及**重要 PR 的终审**；协调者（Claude Opus 5.5）负责拆任务、派活、审核每一个 PR 和日常工作，**审核和自动检查都通过后由协调者合并，然后派下一件事**；实现者（Codex，GPT-6.2 Sol）按任务文件写代码；界面的视觉设计由 Opus 5.5、GPT-6.3 Astra、Gemini 4 Neon 三方一起做。审核分两级：普通 PR 只需协调者审，重要的才交架构师终审，哪些算重要见规则 2 的表。设计和其他 PR 一样，审核通过就合并，由协调者用大白话告诉所有者；只有产品方向、钱、许可证、对用户的承诺、界面的视觉方向，以及会削弱 `AGENTS.md` 里"不可商量"规则的改动，才等所有者决定。原则是：越难反悔的决定越往上交，越具体可验证的事越往下放。先有设计，再有任务。
>
> 2026-12-13 所有者决定：团队协作现在不做；大纲求助的第 6–8 步推迟，先做一个最小的写作工作台并用真实作品试用；剧情分叉暂时用"导出再导入成新项目"；本阶段在"文字变成画面"之前停下，分镜、图像、声音、视频都不开工。协调者据此把本阶段的工作范围定为：做到成品文字，也就是小说和剧本。
>
> 2026-12-14 所有者决定：这个仓库是墨台的**个人版**（一个人、自己的电脑、自己的密钥，不需要注册和权限）；官方网页版在私有仓库里做，跑同一套核心，另加不放进个人版的功能。个人版有什么、怎么改，见 `design/personal-edition.md`；扩展怎么接到核心上，见 `design/extension-points.md`。扩展的设计、任务和代码都在私有仓库，不写进这里。
>
> 2026-12-19 所有者决定“不锁功能”：一位作者自己用得上的功能（AI 审稿、自动查漏洞、AI 剧组、文风学习、翻译、进阶剧本、分镜及各种媒体）全部做进这个仓库，用作者自己的密钥。扩展只剩多人账号与团队、管理员与合规、网页版的计费运营和机构授权。

Inkstage is built by one human owner and several AI roles. This file says which role does what, so that each session can start from the repository alone, without earlier conversations.

The principle: **the harder a decision is to undo, the higher it goes; the more concrete and checkable a piece of work is, the lower it goes.**

## Roles

| | Architect (Claude Fable 5.2) | Coordinator (Claude Opus 5.5) | Implementer (Codex, GPT-6.2 Sol) |
| --- | --- | --- | --- |
| Does | Design documents (story layer, knowledge system, scene workbench, text outputs); changes to the rules in `AGENTS.md`; how a large module is cut into steps, and the trade-offs between phases; the wording of model prompts; final review of important PRs (rule 2); licence, security and business-model questions | Turns the backlog into task files; assigns tasks to the implementer and tracks progress; review of every PR, and the only review for ordinary ones (rule 2); **merges** a PR when rule 6 is met and dispatches the next work; docs and copy; day-to-day work with the owner | Writes code and tests for one task file; opens the PR; lists open questions in it |
| Does not | Write routine task files, track progress, review ordinary PRs, or merge | Change hard rules; make structural decisions that have no design document behind them; merge past a failed check or an unresolved final-review finding | Go beyond the task's scope; change the tech stack; merge |
| Writes to | `docs/design/`, `AGENTS.md`, the decision sections of `docs/tasks/backlog.md` | `docs/tasks/NNN-*.md`, PR comments, the work sections of `backlog.md` | Code, tests, PR descriptions |

**Front-end visual design** — how the screens look and feel: layout, colour, type, spacing, motion — is worked out together by Claude Opus 5.5, GPT-6.3 Astra and Gemini 4 Neon. The visual direction is the owner's choice: where they propose different looks, the owner picks. What the screens must do and how the frontend is structured comes from `docs/design/frontend.md`; the code is written by the implementer from task files, like any other code.

The **owner** decides product direction, the visual direction, and anything about money, licensing or what users are promised. The owner no longer merges PRs and does not approve designs one by one (rule 6), and can stop any merge.

## Rules

### 1. Design before tasks
A task that adds tables, introduces a mechanism used by more than one module, or touches a hard rule in `AGENTS.md` needs a design in `docs/design/` first. If there is none, the coordinator does not write the task; the owner asks the architect for the design.

Small, self-contained tasks (an endpoint on existing tables, a UI screen, a bug fix, docs) need no design.

### 2. Who reviews what
The coordinator reviews **every** PR against its task file: scope, tests, the rules in `AGENTS.md`, CI on both databases. For most PRs that is the only review. Findings that do not block the merge go into `backlog.md` or the next task file, not into another round.

**Important PRs** (called foundation PRs in earlier task files) also get a final review by the architect. A PR is important when a mistake in it would be expensive to find later or to undo:

| Goes to the architect | Coordinator only |
| --- | --- |
| A new owned table, or a change to how ownership is scoped | Endpoints and behaviour on existing tables |
| Roles, permissions, the audit log | A new assist tool on the existing runner (prompt, input and output models, checks) |
| Credentials, encryption, outbound URLs, API tokens | Frontend screens after the shell |
| The model layer, routing, metering, money, append-only tables | Hardening batches and follow-ups from earlier reviews |
| A migration that changes or drops existing columns | Bug fixes, docs, copy, locale files |
| The first PR of a new layer that later work copies (frontend shell, deployment) | |
| Code that removes, restores or overwrites the author's content in bulk (undo, bundle import, a merge) | |
| Anything the coordinator escalates (rule 3) | |

The row on bulk changes to the author's content was added on 2026-12-13: losing an author's work is the most expensive mistake this product can make, and it is not always tied to a new table.

The task file says in its **Review** line which of the two applies; the coordinator sets it from this table when cutting the task.

**Prompts.** The architect writes the wording of every model prompt into the task file before dispatch. The implementer uses it unchanged and the coordinator checks that the file matches the task text. That is the architect's part in a tool task; its code needs no final review.

Applied to the work that is planned today:

| Work | Architect writes | Final review |
| --- | --- | --- |
| Task 019 `arrange` context fixes | — | no |
| Adoption record and undo (`adoption-undo.md`, three steps; undo is dispatched directly after the record) | the design | **yes** — each step, for the reasons in its section 10 |
| Task 020: outline writes check the revision the client saw; export says when a bundle exceeds the import limits (merged in PR #50) | — | no |
| Frontend | [Frontend design](design/frontend.md) | **yes** for the shell: sign-in, API client, error and locale handling; no for screens |
| One-command start: the Windows package first, then Docker and deployment | — | **yes** — keys, exposure, rate limits |
| Extension points, step 1: loader and surface, extension data, extension screens (`extension-points.md` section 14, tasks E1–E3) | `extension-points.md` (revised 2026-12-14) | **yes** for E1 and E2; no for E3 |
| Minimal writing workbench: `scenes`, `scene_versions`, the link from scenes to outline nodes (`story-layer.md` section 11) | scene-workbench design first | **yes** — each task that adds a table |
| Text outputs: novel, then screenplay | design first (output modules, grouping into chapters and episodes) | first module yes, later ones no |
| Story-layer ledger kept by hand: `facts`, `scene_refs`, `knowledge_events`, `threads` (`story-layer.md` section 12) | a design for manual entry first | **yes** — each task that adds a table |
| Clearing the boundary: identity interface, opening without sign-in, removing roles and account management, the page about the web edition, one migration baseline (`personal-edition.md` section 8, tasks P1–P5) | `personal-edition.md` | **yes** for P1, P2, P3 and P5; no for P4 |
| *Not here* — admin console API, API tokens, accounts for several people: they belong to the web edition | — | — |
| *Postponed (owner, 2026-12-13)* — design step 6: `guide` | prompt and the genre decision lists | no |
| *Postponed* — design step 7, the core's part: router `avoid` (task A1). Cut before the second reviewer | — | **yes** — routing |
| *Postponed* — design step 8, the core's part: `web_search` on a request, the `search` usage unit, citations | — | **yes** — model layer, new usage unit |
| Review of a scene's text: the logic reviewer (task 110), then its screen (task 111); later the setting reviewer, the second reviewer and the director | the task files; prompts by the architect | **yes** for 110 (new owned tables, first reviewer); no for 111 |
| *Planned (owner, 2026-12-19: core)* — the tools of steps 7 and 8, the AI crew, automatic checking, learning style, translation, advanced screenplay work (`extension-points.md` section 1.1) | one design each, first | **yes** — each task that adds a table or a model-layer change |
| *Later* — extension points: `Payer`, with the hosted service | `extension-points.md` section 3, re-checked against the router | **yes** — model layer |
| *Not built now (owner, 2026-12-13)* — organisations and team work | a design in this repository first (`extension-points.md` section 6) | **yes** |
| *Planned, after this phase (owner, 2026-12-19: core)* — storyboard, image, comic, audio, video, with the model-layer capabilities they need | one design each, first | **yes** for the model layer |

**When the second level ends.** Final review is for building the foundations. When every row marked **yes** above that belongs to this phase is merged and every module has an approved design in `docs/design/`, the owner removes the architect column from this rule. After that the architect is brought in for new designs, changes to `AGENTS.md`, and escalations.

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

A decision that is only in a chat or a meeting does not exist. Whoever makes it, or is asked to record it, writes it to one of the places above in the same session.

### 5. Task files
The coordinator writes task files in the shape of the existing ones: a Chinese summary, goal, scope, tests required, acceptance criteria, out of scope. One task is one PR and should be reviewable in one sitting; split anything larger.

### 6. Merging
The coordinator merges a PR when all of these hold, and not before:

1. **Its required review has passed.** For an ordinary PR, the coordinator's own review. For an important PR (rule 2), the coordinator's review and then the architect's final review, with every blocking finding of either resolved in the PR.
2. **CI is green** on the head commit: lint, type checks and tests, on SQLite and PostgreSQL.
3. **Its open questions are settled**: each is answered in the PR, or written into `backlog.md` or the next task file.

Then the coordinator merges, brings `backlog.md` and the sequence below up to date if the merge changed them, and dispatches the next work.

- A role does not give the required review of its own work. A PR written by the architect (a design, a prompt, a change to `AGENTS.md`) is reviewed by the coordinator. The coordinator's own task files and docs need no second reviewer, as long as they touch nothing in the left column of rule 2.
- **A design in `docs/design/`, or a change to `AGENTS.md`, merges like any other PR**: after its required review and CI, with its open questions settled. When it merges, the coordinator tells the owner in plain language what was decided and what it means for them.
- **What waits for the owner:** choices about product direction, money, licensing, what users are promised, the visual direction, and any change that weakens a non-negotiable rule in `AGENTS.md`. The coordinator names that choice and asks about it alone. Where it can be separated, the rest of the PR does not wait.
- If the coordinator and the architect disagree about a finding, the PR waits and the owner decides.
- Nobody merges with a failing check, and nobody overrides a check to merge.

## Current sequence

The owner's goal for this phase is to stop before text becomes pictures. From that goal the coordinator has set the working scope: the phase ends with **finished text**, a novel and a screenplay produced from the author's story. Turning text into pictures or sound is not started in this phase.

1. **Adoption safety.** Tasks 019 and 020, adoption records, undo and readoption are on main.
2. **The browser app.** The shell, outline editor, first adoption flows and portable Windows package are on main. The remaining Help flows, Docker and the accessibility pass are in the [frontend build order](design/frontend.md#13-build-order). The extension loader still waits for the first feature that needs it.
3. **A minimal writing workbench.** Scene planning is in the browser. The writing and version interfaces follow the [workbench build order](design/scene-workbench.md#14-build-order), then the owner's trial.
4. **Text outputs.** The layout stores and bundle version 3 are merged. The novel, manuscript import and screenplay steps follow the [text outputs build order](design/text-outputs.md#12-build-order). This is where the phase ends.

Alongside 3 and 4, needing no code: the owner runs the extraction experiment (`story-layer.md` section 8) on real scenes.

After the phase, the owner's order of 2026-12-14: clear the boundary, then move code, then build new things. In this repository that is: extension points step 1 (tasks E1–E3); then tasks P1–P5 of `personal-edition.md` section 8, which give the personal edition one owner and no sign-in and take roles and account management out; then what the web edition needs from the core (`Payer`). New work for the personal edition, in an order set by the owner and the architect from what the trials show: first the review of a scene's text (tasks 110 and 111, owner's decision of 2026-12-19), then the story ledger kept by hand, `guide`, and the other features of `personal-edition.md` section 1.1. Organisations wait for a design in this repository.

An alternative plot line is handled, for now, by exporting the project and importing it as a new one.
