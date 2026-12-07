# Workflow — who does what

> 中文摘要：三个角色的分工。架构师（Claude Fable）只管大模块怎么拆：设计文档、硬规则、阶段规划，以及模型提示词的措辞；协调者（Claude Opus）负责拆任务、给 Codex 派活、**审核每一个 PR（只审一轮，不再有架构师终审）**和日常工作；实现者（Codex）按任务文件写代码。架构师只在三种情况下被叫来：要开新模块、要改硬规则、协调者主动上报。原则是：越难反悔的决定越往上交，越具体可验证的事越往下放。先有设计，再有任务。

Inkstage is built by one human owner and three AI roles. This file says which role does what, so that each session can start from the repository alone, without earlier conversations.

The principle: **the harder a decision is to undo, the higher it goes; the more concrete and checkable a piece of work is, the lower it goes.**

## Roles

| | Architect (Claude Fable) | Coordinator (Claude Opus) | Implementer (Codex) |
| --- | --- | --- | --- |
| Does | Design documents (story layer, knowledge system, scene workbench); changes to the rules in `AGENTS.md`; how a large module is cut into steps, and the trade-offs between phases; the wording of model prompts; licence, security and business-model questions | Turns the backlog into task files; assigns tasks to the implementer and tracks progress; **the review of every PR**; docs and copy; day-to-day work with the owner | Writes code and tests for one task file; opens the PR; lists open questions in it |
| Does not | Write routine task files, track progress, or review PRs (unless the coordinator escalates one) | Change hard rules; make structural decisions that have no design document behind them | Go beyond the task's scope; change the tech stack |
| Writes to | `docs/design/`, `AGENTS.md`, the decision sections of `docs/tasks/backlog.md` | `docs/tasks/NNN-*.md`, PR comments, the work sections of `backlog.md` | Code, tests, PR descriptions |

The **owner** decides product direction, approves designs, merges PRs, and is the only one who decides anything about money, licensing or what users are promised.

## Rules

### 1. Design before tasks
A task that adds tables, introduces a mechanism used by more than one module, or touches a hard rule in `AGENTS.md` needs a design in `docs/design/` first. If there is none, the coordinator does not write the task; the owner asks the architect for the design.

Small, self-contained tasks (an endpoint on existing tables, a UI screen, a bug fix, docs) need no design.

### 2. One review, by the coordinator
The coordinator reviews **every** PR against its task file and is the only reviewer: scope, tests, the rules in `AGENTS.md`, CI on both databases. When the coordinator approves, the owner merges. There is no second round by the architect. (Until Task 010 there was one, for the foundations: accounts, isolation, credentials, metering. Those are built and guarded by tests.)

For a PR that touches any of the following, the coordinator's review says explicitly, point by point, what was checked — these are the places where a mistake costs the most:
- roles, permissions or the audit log
- ownership scoping and data isolation
- credentials, encryption or outbound URLs
- metering, money or append-only tables
- database migrations that change or drop existing columns

Findings that do not block the merge go into `backlog.md` or the next task file, not into another review round.

### 3. Escalate when unsure, and bring the material
The architect is brought in for three things only: a new module that needs a design (rule 1), a change to `AGENTS.md`, and an escalation from the coordinator.

The coordinator stops and escalates to the architect when:
- a task file conflicts with `AGENTS.md`
- a PR needs an exception to a rule in `AGENTS.md`, or the coordinator cannot tell whether one of the points listed in rule 2 holds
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

1. Tasks 001 → 004, in order. None depends on an unwritten design.
2. In parallel, the architect writes `docs/design/story-layer.md`. It blocks character cards, world entries and everything after them, not tasks 001–004.
3. After Task 004 is merged, the owner runs one real scene by hand through the playground to measure cost. The scene-workbench design starts from those numbers.
