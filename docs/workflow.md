# Workflow — who does what

> 中文摘要：三个角色的分工。架构师（Claude Fable）负责设计文档、硬规则、阶段规划和关键 PR 的终审；协调者（Claude Opus）负责拆任务、给 Codex 派活、PR 初审和日常工作；实现者（Codex）按任务文件写代码。原则是：越难反悔的决定越往上交，越具体可验证的事越往下放。先有设计，再有任务。

Inkstage is built by one human owner and three AI roles. This file says which role does what, so that each session can start from the repository alone, without earlier conversations.

The principle: **the harder a decision is to undo, the higher it goes; the more concrete and checkable a piece of work is, the lower it goes.**

## Roles

| | Architect (Claude Fable) | Coordinator (Claude Opus) | Implementer (Codex) |
| --- | --- | --- | --- |
| Does | Design documents (story layer, knowledge system, scene workbench); changes to the rules in `AGENTS.md`; phase planning and trade-offs; final review of sensitive PRs; licence, security and business-model questions | Turns the backlog into task files; assigns tasks to the implementer and tracks progress; first review of every PR; docs and copy; day-to-day work with the owner | Writes code and tests for one task file; opens the PR; lists open questions in it |
| Does not | Write routine task files or track progress | Change hard rules; make structural decisions that have no design document behind them | Go beyond the task's scope; change the tech stack |
| Writes to | `docs/design/`, `AGENTS.md`, the decision sections of `docs/tasks/backlog.md` | `docs/tasks/NNN-*.md`, PR comments, the work sections of `backlog.md` | Code, tests, PR descriptions |

The **owner** decides product direction, approves designs, merges PRs, and is the only one who decides anything about money, licensing or what users are promised.

## Rules

### 1. Design before tasks
A task that adds tables, introduces a mechanism used by more than one module, or touches a hard rule in `AGENTS.md` needs a design in `docs/design/` first. If there is none, the coordinator does not write the task; the owner asks the architect for the design.

Small, self-contained tasks (an endpoint on existing tables, a UI screen, a bug fix, docs) need no design.

### 2. Two levels of review
The coordinator reviews **every** PR against its task file: scope, tests, the rules in `AGENTS.md`, CI on both databases.

A PR also goes to the architect for final review when it touches any of:
- roles, permissions or the audit log
- ownership scoping and data isolation
- credentials, encryption or outbound URLs
- metering, money or append-only tables
- database migrations that change or drop existing columns
- anything the implementer listed under **Open questions**

Tasks 002, 003 and 004 all fall under this list.

### 3. Escalate when unsure, and bring the material
The coordinator stops and escalates to the architect when:
- a task file conflicts with `AGENTS.md`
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

### 6. Parallel lanes
From Task 006 on, independent tasks run at the same time, each in its own Codex session and branch. The coordinator names the lanes when dispatching.
- Two tasks may run in parallel only if neither needs the other's code. The task file says so in its **Prerequisite** line.
- At most one open PR at a time may add a migration on top of a given head. When two migration PRs are open, the one merged second rebases onto `main` and points its migration's `down_revision` at the new head before merging; `alembic heads` must show one head.
- Shared files (isolation registry, locale files, `conftest.py`) conflict often but trivially: the PR merged second rebases and keeps both sides.
- Batches of small, unrelated fixes from the backlog are one task file and one PR, so they cost one review, not one each.

## Current sequence

1. Tasks 001 → 004, in order. None depends on an unwritten design.
2. In parallel, the architect writes `docs/design/story-layer.md`. It blocks character cards, world entries and everything after them, not tasks 001–004.
3. After Task 004 is merged, the owner runs one real scene by hand through the playground to measure cost. The scene-workbench design starts from those numbers.
4. After Task 005, three parallel lanes: Task 006 (entities), Task 007 (ideas) and Task 008 (hardening batch, no migration). 006 and 007 both add a migration: whichever merges second re-points it (rule 6).
