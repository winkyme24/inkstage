# Task 011 — Assist runs: runner, runs and items, context, `free_question`

> 中文摘要：求助的地基。新增求助记录（runs）和结果条目（items）两张表、一个很小的后台运行器、组装"给模型看什么"的上下文函数和 manifest，以及第一个真正能用的工具"随便问"（free_question）。脉络节点加上 revision 计数，作者改内容或移动时加一，同级重排不变。顺带完成之前排定的迁移：`ideas.check` 改名为 `verification`、ideas 列表索引。采纳写回和"导入大纲"在 Task 012。依据 `docs/design/outline-and-assist.md` D4、D5、D8、第 3、5、7、8、10、11 节和第 16 节第 3 步。

**Prerequisite:** Tasks 009 and 008 merged. Task 010 may run in parallel (no shared migration; whichever merges second rebases). Task 012 builds on this task. **Read `AGENTS.md` (rules 1, 2, 3, 7, 9), `docs/design/outline-and-assist.md` (D2, D4, D5, D8, §3, §5, §7, §8, §10, §11, §14), and `app/ai/router.py`, `app/ai/metering.py`, `app/services/outline.py` first.**

**Review:** new owned tables, a change to an existing table, background execution and model calls → coordinator review, then architect final review; the architect also reviews the `free_question` prompt.

> **Confirmed by the architect (2026-12-06):**
> 1. Item kind `answer` exists: content `{text}`, states `open` / `dismissed`. Options asked for are ordinary `option` items, adoptable only when the run has a node or span anchor.
> 2. A cancelled run is `cancelled`; its action is `interrupted`. No change to the `actions` CHECK. From now on `interrupted` on an action means "stopped before it finished, by a restart or by the author"; `failed` means "ended with an error".

## Goal

Every later tool is "a prompt, an input schema and an output schema" (design D4). This task builds everything around that once, and proves it end to end with the simplest tool.

## Scope

### 0. Close the credential-availability gap first (architect, PR #25 final review)

Do this before anything else, in its own commit:
- `resolve()` in `app/ai/router.py` counts `active` and `disabled` credentials as existing but not `invalid` ones. Treat `invalid` like `disabled`: when the user has credentials for the tier but none is usable, return `ai.no_usable_credentials`, not `ai.no_credential_for_tier`.
- An explicit `credential_id` whose credential is `invalid` also returns `ai.no_usable_credentials` (422), no longer 404.
- `ai.no_usable_credentials` carries the reasons as counts in `params`: `{disabled, invalid, over_cap}`.
- One test per case: only disabled, only invalid, only over cap, a mix (counts correct), explicit disabled, explicit invalid; streaming and non-streaming give the same code and params.

### 1. Migration `0010`

- `outline_nodes.revision` — integer, not null, server default `1`, CHECK `>= 1`. Existing rows get 1.
- `assist_runs` and `assist_items` per design §7 (fields below), both project children (`*project_child_constraints(...)`, `UNIQUE (id, owner_id, project_id)` on runs as the target of the items key).
- `outline_nodes.origin_item_id` gets its composite foreign key: `(origin_item_id, owner_id, project_id) → assist_items (id, owner_id, project_id)` (so `assist_items` also has `UNIQUE (id, owner_id, project_id)`). Nullable, as now.
- `ideas.check` → `ideas.verification` (rename, data kept; model, API field and tests follow). Index `ix_ideas_project_created (project_id, created_at, id)`.
- Downgrade reverses all of it.

### 2. `outline_nodes.revision`

- Starts at 1 on create (single, bulk). **+1** when the author changes the node: a `PATCH` that changes at least one field (a no-op PATCH changes nothing), and a `move` (any call that is accepted, including unplace).
- **Not** changed by renumbering a sibling group, nor on the siblings around a move or insert.
- Soft delete does not change it.
- Returned in every node response.

### 3. Tables (design §7)

`assist_runs`: `tool`, `status` (`queued` / `running` / `succeeded` / `failed` / `interrupted` / `cancelled`), `step`, `anchor` (JSON), `session_id`, `input` (JSON), `options` (JSON `{second_review, auto_context}`), `manifest` (JSON), `independence` (nullable), `error_code`, `partial` (bool), `action_id` (composite key to `actions (id, owner_id)`), `finished_at`, `erased_at`, `updated_at`.

`assist_items`: `run_id` (composite key `(run_id, owner_id, project_id) → assist_runs`), `position`, `kind` (`option` / `finding` / `question` / `proposal` / `verdict` / `answer`), `content` (JSON), `agreement`, `unanchored`, `verification` (nullable JSON), `state`, `note` (≤ 500), `updated_at`. CHECK constraints for `kind` and `state`.

Neither table is append-only (erasure changes content). Both are registered in the isolation suite.

### 4. Tools as data

`app/services/assist/tools.py`: a registry `tool code → (anchor kinds allowed, input model, item models, catalogue role and tier, prompt file)`. Only `free_question` is registered in this task; `import_outline` comes in Task 012. Unknown tool → `validation_failed`. Input and item content are Pydantic models with `extra="forbid"`, text through the shared text type.

### 5. Anchors

`{}` (whole outline), `{node_id}`, or `{parent_id, after_id, before_id}` (a span / place among siblings, any of the three nullable). Every id is validated through the outline store of the same project on create (`reference_missing` otherwise, as elsewhere). `free_question` accepts all three.

### 6. Context assembly (design §5)

One function, `assemble_context(store…, run) → (blocks, manifest)`, in `app/services/assist/context.py`:
1. **Frame** — theme, genres, tags if present, rigour, project rules whose `applies_to` matches the tool (or is null).
2. **Map** — every live node: title, state, pinned, indented by level; unplaced listed separately.
3. **Surroundings in full** — bodies and purposes of the anchor's nodes; up to 20 nearest upstream nodes (tree order before the anchor); every pinned node downstream plus up to 20 nearest fixed downstream nodes; the anchor's ancestors. For `{}`: nothing here.
4. **Cast** — full cards of entities referenced by the nodes in part 3, plus `entity_ids` selected on the run; at most 20 cards and 24 000 characters, through `character_brief` with new viewers `writer` and `reviewer` (both see everything; unknown viewer still raises). Roster only for tools that ask for it (none in this task).
5. **Author's words** — the run's input.

Parts 1, 2, 4 are sent as a stable prefix with `cache=True`. Everything from the author is delimited as material. **Manifest**: `{nodes: {id: revision}` for every node in parts 2–3, `surroundings: [ids of part 3]`, `span: [ids of the live siblings strictly between the two ends, in order]` for a span or place anchor (empty list when there are none), `entities: {id: revision}`, `rules: [ids]`, `prompts: {name: version}`, `steps: [{provider, model, call_id}]}`.

### 7. Runner (design §10)

`app/services/runner.py`: `spawn(run_id, coroutine)` with strong references; the task opens **short** transactions to set `status` / `step` / `manifest` and insert items; **no transaction or pooled connection is held across a provider call** (test it). Cancel cancels the task, the model layer records in-flight calls as `aborted`, the run becomes `cancelled`. Startup: `queued` / `running` runs become `interrupted` (alongside `interrupt_stale_actions`); shutdown cancels running tasks first. Single process.

Each run opens one action of type `assist.<tool>` with the project, and closes it with the run: `succeeded` or `failed` as today, and `interrupted` when the run was cancelled. `open_action` currently marks every abnormal exit `failed`; extend it so that cancellation ends the action as `interrupted` (a small, tested change in `app/ai/metering.py`).

### 8. Model calls and output (design §11)

- Through `AiRouter` only, with a `CallContext` carrying user, action, project and role. Catalogue role `assist`, tier `strong` for `free_question`.
- Send the tool's JSON schema where the adapter supports `json_schema`; otherwise ask for JSON and parse leniently (strip fences, outermost value).
- Validate items one by one: drop invalid ones and mark the run `partial`; none valid → `failed` with `assist.unparseable_output`. Provider errors fail the run with their `ai.*` code; `ai.outcome_unknown` is never retried.
- Entity names in proposed nodes matched to cards by exact name or alias in the project; unmatched stay text.
- **No prompt, outline, passage or item text in logs** (rule 1).

### 9. `free_question`

Prompt file `server/app/prompts/free_question.md` with a `version` header, in English, telling the model to answer in the project's writing language, built on the shared frame of design §13. Input: `{question (1–4 000), want_options: bool}`. Output: one `answer` item; if `want_options`, also 3–5 `option` items in the design D3 shape (`title`, `flavour`, `nodes`, `holds_because`, `draws_on`, `does`, `sets_up`, `costs`, `conflicts_with`). Options are stored; adopting them is Task 012.

### 10. API (design §8), under `/api/projects/{project_id}/assist`

- `POST /runs` → `202` with the run. At most **2** runs `queued` or `running` per user across projects (`assist.too_many_runs`, 429).
- `GET /runs` (newest first; filters `tool`, `status`, `session_id`; erased runs excluded), `GET /runs/{id}` (with items, `independence`, and `cost_usd` / `known_cost_usd` / `unknown_cost_calls` from the run's action, per rule 7).
- `POST /runs/{id}/cancel`.
- `PATCH /runs/{id}/items/{item_id}` — `{state?, note?}`; allowed states per kind.
- `DELETE /runs/{id}` — **erases**: `input`, `anchor`, `manifest` → `{}`, every item's `content` → `{}` and `note` → null, `erased_at` set, in one transaction; afterwards 404 and not listed. A running run is cancelled first. Nodes already adopted keep their `origin_item_id`.

## Tests required

- §0: the cases listed there.

All with the fake adapter and scripted outputs, on both engines:
- Revision: +1 on a real PATCH and on each move/unplace; unchanged on no-op PATCH, on renumbering (siblings and the moved node's neighbours), on soft delete; bulk-created nodes start at 1; migration gives existing rows 1.
- Migration: `ideas.check` data survives the rename; downgrade restores it.
- Context (design §14 "Context"): the map lists every live node; surroundings contain the anchor, upstream, pinned and fixed downstream within the caps, and ancestors; cast from node references and selection within both caps; rules filtered by `applies_to`; author text delimited; manifest equals what was sent (ids and revisions).
- Runner: `queued → running → succeeded`, `failed` with the provider code, `partial`; cancel → `cancelled`, action `interrupted`, in-flight call `aborted`; restart marks `queued`/`running` as `interrupted`; concurrency cap 429 across two projects; **no pooled connection checked out during the fake model call**.
- Output handling: fenced and bare JSON; one invalid item dropped → `partial`; all invalid → `assist.unparseable_output`.
- `free_question` on a project with two nodes and nothing else; with and without `want_options`.
- Items: state transitions allowed per kind; note limits.
- Erasure: content wiped, row kept, 404 afterwards, cost still attributable through the action; an adopted node (inserted directly in the test) keeps `origin_item_id`.
- Keys: a direct insert of an item under another owner's run, or a node whose `origin_item_id` points at another project's item, is rejected by the database on both engines; metadata test covers both new tables.
- Isolation and route completeness for every new route; another user's run or item → 404.
- No prompt, input or item text in logs at DEBUG.
- Locale keys for every new error in both languages.

## Acceptance criteria

- An author can ask a question about their outline through the API, poll the run, read the answer and options, mark items, and delete the run; another user sees none of it.
- Migration `0010` runs on SQLite and PostgreSQL; `alembic check` passes; CI green on both.

## Out of scope

Adoption and `import_outline` (Task 012). Every other tool. Router `avoid`, second review and reconcile. Online verification. SSE progress (comes with the frontend). The frontend.
