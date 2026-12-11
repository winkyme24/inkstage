# Backlog — postponed work and the decisions already made for it

> 中文摘要：这里记录被有意延后的工作，以及审查时已经定下的规则。等到要做的时候，从这里拆出正式的任务文件。这里的内容现在都不要实现。

Nothing here is to be implemented until it becomes a numbered task file. The notes under each item are constraints that task must respect.

## Next up

### Story-layer design — proposed
`docs/design/story-layer.md` is written and awaits owner approval. No task may create story tables before it is approved. Its section 9 gives the build order; its section 8 describes an experiment to run after Task 004 and before any task creates `scenes`, `facts` or `knowledge_events`.

### Frontend shell and Docker
Login, settings (keys, usage), project list, playground. `docker compose up` for self-hosting.

### First writing features (phase 1 of the roadmap)
Project settings, character cards, world entries, idea pool, single-question help, logic and period review, import/export. Depends on the story-layer design.

- Cut so far (design §9 step 1, after Task 003): Task 005 project settings and rules, Task 006 entities, Task 007 idea pool.
- `docs/design/outline-and-assist.md` is **approved** (PR #22). Tasks are cut from its section 16, in eight steps:
  - Step 1 → **Task 009** outline nodes. Step 2 → **Task 010** export, import and settings `tags` (after Task 009).
  - Step 3 → **Task 011** (runner, runs and items, context and manifest, `outline_nodes.revision`, the `origin_item_id` key, the `ideas.check` rename and index, `free_question`) and **Task 012** (adoption with the revision check, `import_outline`). Both carry questions for the architect at the top; dispatch after they are answered.
  - Step 4 → **Task 013** (`bridge`, `justify`, `ground_emotion`, plus §0 from the Task 012 review) and **Task 014** (`enrich_cast`, roster). Prompts written by the architect into the task files before dispatch. Then the owner's trial (design §15).
  - **Task 015**: Task 010 hardening from the PR #34 review (record limits, `created_at` range, lighter Markdown escaping). Coordinator review only.
  - Step 4 done (Tasks 013, 014; `enrich_cast` prompt v2 by the architect in PR #40, which lets side-line nodes name the new figure).
  - **Owner's trial** (design §15) with **Task 016**, an interactive trial script (Chinese prompts, summary without manuscript text) so the trial needs no code. `stress_test` is tried after step 5.
  - Step 5 → **Task 017** (`stress_test`, `flesh_out`) and **Task 018** (`arrange`, with the explicit order column for unplaced nodes). Prompts and decisions written in by the architect (2026-12-11); ready to dispatch. Task 017 is coordinator review only; Task 018 gets an architect final review.
  - Step 5 done (Tasks 017, 018). **Task 019**: `arrange` context fixes from the PR #47 review. Coordinator review only.
  - Steps 6–8 follow the design's order.
- Merging a bundle into an existing project, and importing cards from free text, are left for later.
- Deferred to the scenes task: `ideas.placed_scene_id` and the `placed` status (no `scenes` table yet).

### Extension points
`docs/design/extension-points.md` is **approved** (2026-12-11). Step 1 (loader, routes, features endpoint, isolation registry) is cut together with the frontend shell; step 2 (`Payer`) when work on the hosted service starts. Both get an architect final review.

### Background runner for multi-call actions
In-process asyncio tasks, status in the database, progress over SSE (`AGENTS.md` tech stack). Build it with the first feature that makes several model calls. Its minimal form (polling, no SSE) is specified in `docs/design/outline-and-assist.md` section 10.

## Later

### Admin console API
- HTTP endpoints for creating, disabling and re-roling accounts, and for reading the audit log.
- Every one of them applies the hard rules in `AGENTS.md` rule 4, in particular **target strictly below the actor**.
- **No endpoint exposes another user's creative content** (decided 2026-12-06). Usage reports show totals and metadata only.
- Record refused attempts as well as successful actions.
- User groups, if wanted, need their own table and design; nothing refers to groups today.

### API tokens
For the "every feature has an API" promise. Add beside the cookie in `get_current_user`.

### Platform key pool and credits (hosted version)
Built as a closed extension, outside this repository, attached through the `Payer` interface in `docs/design/extension-points.md` section 3. Its design lives with that code. The constraints below stay here because the core's side of the interface must honour them.
- Credentials owned by the platform; routing weights and per-user assignments.
- **The billing source of an action is fixed when the action starts.** No failover from a user's own key to the platform pool, or the reverse, in the middle of an action.
- Credits are integers in an append-only ledger. Balance checks and reservations take a row lock on the user so concurrent actions cannot both spend the same balance.
- Action lifecycle: rough estimate (upper bound from `max_tokens`; clearly labelled approximate) → reserve → run → settle. A failed action is charged for what it actually used. A stale reservation is released by the same reaper that marks actions `interrupted`. Define what happens when actual cost exceeds the reservation before writing code.
- One conversion rate from USD to credits, not two multipliers.
- Operator top-up limits need a per-day total as well as a per-transaction cap.
- Runtime-editable prices need price history; today's `unit_price_per_million` on each usage line already keeps past records correct.

### Provider presets
- In the key settings, offer named presets for common OpenAI-compatible providers (for example DeepSeek, xAI Grok, Google Gemini's OpenAI-compatible endpoint) that fill in `base_url` and suggested `tier_models`. Presets are data shipped in `server/config/` and editable by self-hosters; the credential is still stored as `openai_compatible`.
- Each preset documents its known gaps (prompt caching, usage fields, reasoning controls). The model layer keeps recording unknown usage as null (`AGENTS.md` rule 7).
- A native adapter for a provider (for example Google's own API) is a separate task, cut only when a compatibility gap actually hurts.
- Task 004 review: the `openai_compatible` adapter must use the Chat Completions endpoint, which these providers support, not the newer Responses API.
- A preset's `base_url` goes through exactly the same validation as a hand-typed one, at save time and at call time (architect, tasks 005–007 review).

### Other capabilities
Image, audio, video, 3D adapters and their units (`image`, `second`).

## Decisions made on 2026-12-06 (constraints for the tasks above)

### Contributor agreement: CLA
- Outside contributions require a **licence-grant CLA**: contributors keep their copyright and grant the project owner the right to license their contribution under other terms as well. Not a copyright assignment.
- The open-source edition stays under AGPL-3.0. This promise is stated in the README.
- Before the first outside PR is merged: have the CLA text reviewed by a lawyer, add `CLA.md` and `CONTRIBUTING.md`, and enable a CLA-signing bot on pull requests. Until then, outside PRs stay unmerged.

### No access to user content
See `AGENTS.md` rule 4. Compliance review for a hosted deployment, if ever needed, is a separate off-by-default setting: disclosed in the terms of service, every access visible to the affected user.

### Review independence (scene workbench)
- Hard rule: the writer and the reviewer are never the same model call, and the reviewer never sees the first reviewer's verdict or reasoning before forming its own.
- A different vendor is preferred, not required. Three levels, chosen automatically from the user's credentials and shown next to every review result:

| User has | Second review by | Label |
| --- | --- | --- |
| keys for two vendors | the other vendor | cross-vendor |
| one vendor, two models | the other model | same-vendor |
| one model | a separate call of the same model | single-model |

- No level blocks the run. The UI may suggest adding a second vendor.
- "Logic and aesthetics reviewed by Claude" is a default in `models.yaml` roles, not a rule.

### Cost defaults (scene workbench)
- Actors use the `fast` tier; reviewers and the writer use `strong`. All configurable.
- A per-scene budget (default 2 USD, per project) and an estimate shown before a run.
- Full review only for the versions the author shortlists; the other versions get a hard-flaw check on the `fast` tier.
- Default batch: two expected versions plus one surprise. A cap on dialogue rounds.
- Character cards and scene setup are sent as a cacheable prefix.
- **Before building the workbench:** run one real scene by hand through the playground (Task 004) and replace the planning estimate (about 0.5M input and 35k output tokens per scene) with measured numbers.

### Project plan
The plan document is at v0.4 and reflects everything above. Where the plan and this repository disagree, the repository wins.

## Follow-ups from code review (coordinator)

- **Expired sessions** (from Task 002): rows past `expires_at` are never purged. Delete them on login or with a CLI command.
- **Allowed origins** (from Task 002): `INKSTAGE_ALLOWED_ORIGINS` defaults to empty, so browser writes are refused until it is set. The frontend/Docker task must set or derive it (e.g. from a public URL setting) and document it.
- **Profile locale error** (from Task 002): `PATCH /api/me` with an unsupported locale should return `validation_failed` with the field in `params`, like other validation errors.
- **Lockout used against the owner** (architect, Task 002): anyone who knows the admin's email can keep it locked out. Before exposing the server to other users: key the throttle on email + client address or use growing delays instead of hard lockout, and add a CLI command to clear a lock.
- **Unauthenticated argon2 work** (architect, Task 002): the Docker/deploy task puts a per-address rate limit in front of `/api/auth/login`.
- **SQLite write contention** (architect, Task 002): deferred `BEGIN` can fail the read-to-write upgrade under concurrent writers. Task 004 decides between `BEGIN IMMEDIATE` for writing requests and a retry.
- **Trash and restore for entities** (architect, tasks 005–007 review; for the frontend task): soft-deleted entities have no undelete endpoint yet. Add a trash view and restore with the frontend.
- **Managing super admins** (architect, Task 002): the admin-console task hard-requires `admin` for these routes; no configurable permission.
- **Forced password change** (architect, Task 002): reject reusing the current password.
- **Relationships to owned models** (from Task 003) — **decided**: no `relationship()` from a non-owned model to an owned model. The rule is in `AGENTS.md` rule 3 (PR #9) and enforced by the metadata test added in PR #8.
- **Pasted keys with whitespace** (from Task 003): strip leading and trailing whitespace from a credential key on create.
- **IPv6 forms embedding IPv4** (from Task 003, for Task 004): the architect confirmed that on the Python version used, 6to4 and NAT64 forms are already rejected without the override (`is_private` / `is_reserved`). Task 004's call-time check keeps a test for them so a Python upgrade cannot silently change it.
- **Route completeness** (architect, Task 003) — **assigned to Task 005 §4**: every route in `app.routes` is either exercised by the isolation suite or on an explicit allow-list of routes that return no owned data; the registry describes nested resources.
- **Bind ciphertext to its row** (architect, Task 003; in Task 004 or right after): someone with database write access but without the master keys could copy a victim's ciphertext into their own credential, or point a victim's `openai_compatible` credential at their own server, and receive the key on the next call. Authenticate `id`, `owner_id`, `provider` and `base_url` together with the key (include them in the encrypted payload and compare on decrypt).
- **Link-local under the override** (architect, Task 003): with `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`, `169.254.169.254` and `fe80::/10` are still accepted. Block link-local even under the override: local models never live there, cloud metadata does.
- **Cap precision** (architect, Task 003): a `monthly_cap_usd` with more than nine decimal places is rounded, so a tiny positive cap can become zero and block everything. Reject it with `validation_failed` instead of rounding.
- **DNS timeout** (architect, Task 003): save-time `base_url` validation resolves DNS without a timeout. Add one, and treat a timeout as invalid.

## Deployment checklist (before the first real use on the server)

- **OpenAI live check — done 2026-12-06:** three calls (non-streaming, streaming with reasoning, `openai_compatible` through the pinned transport) recorded 32 input and 171 output tokens, exactly matching the OpenAI usage page.
- **Anthropic live check** (deferred by the owner from Task 004 on 2026-12-06): one non-streaming and one streaming call per Claude model in the catalogue, one with `temperature` set; compare tokens and cost with the Anthropic console. If a model rejects `temperature`, the adapter raises `NotSupported` before sending.
- **One-command smoke test**: add `python -m app.cli smoke-test` that logs in as a given user, calls each configured credential once (non-streaming and streaming) through the router, and prints pass/fail with recorded tokens and cost, so live checks no longer need manual steps.

## Follow-ups from the Task 004 review (architect)

- **Ordinary write requests on SQLite** still start with a deferred `BEGIN`; use the immediate session factory for non-GET requests on SQLite.
- **Cap check cost:** aggregate in SQL (sum of known costs plus a count of unknown-cost calls) before the workbench makes thousands of calls a month.
- **403 is not always a dead key:** only 401 marks a credential `invalid`; a 403 (model not enabled, region, WAF) fails over without invalidating.
- **Pinned address fallback:** try the validated addresses in order on connect failure, not only the first (IPv6 that resolves but does not route).
- **Outbound proxy:** an explicit proxy setting for the two official adapters, for self-hosters who can only reach the APIs through a proxy (`trust_env` stays off for pinned calls).
- **Distinct error when every key was skipped** (over cap, disabled), instead of `ai.all_credentials_failed` with an empty list.
- **HTTP client per call** costs a TLS handshake each time; pool per credential when the workbench needs it.

## Follow-ups from the Task 005 review

- **NUL characters in user text** (architect): rule text rejects `\x00`, but project names and other plain string columns do not; on PostgreSQL that is a 500 instead of `validation_failed`. Define one shared text type for user-entered strings and use it everywhere.
- **Derived coverage for singleton sub-resources** (coordinator, architect): settings and the metering routes are added to the covered set by hand. Let the isolation registry describe them so their coverage is derived like the rest.
- **PostgreSQL suite over one minute** (coordinator, architect): about 63 s at Task 005. Bring it back under a minute before Tasks 006–007 add more generated tests (e.g. one migrated schema per session with truncation between tests, or parallel runs).

## Follow-ups from the Task 006 review

In progress:
- **`usage_events` insert-or-replace hole** (architect, PR #16 review point 2): on SQLite, `REPLACE` with a new `id` and an existing `(call_id, unit)` overwrites a billing line. A small fix PR is under way (branch `fix/usage-events-replace-guard`): migration `0007` recreates the SQLite trigger with `unique_key=("call_id", "unit")`, plus a completeness test derived from model metadata (`AGENTS.md` rule 5). Coordinator review only.

Later (architect):
- **Writes without the project lock are possible by construction.** `EntityStore.for_project(lock=False)` returns an object with `create` / `replace` available. The store should remember whether it holds the project lock and refuse writes when it does not. Do it the next time this file is touched (Task 007 or the trash feature).
- **Undelete must re-check place cycles.** A chain through a deleted place is treated as ended, so a cycle can exist "through" a deleted node and is harmless while it stays deleted. The future trash-and-restore feature must run the place-chain check when it brings an entity back.
- **N+1 on entity lists.** `output()` resolves references with one query per entity; resolve them per page in one batch when lists grow.

Later (coordinator):
- **Record where a restore came from** (`restored_from` on the revision row): the history list cannot tell a restore from an edit today. Useful for retcon analysis (design D4).
- **Search cost.** Entity `q` search scans the project in batches on every request; fine at hundreds of entities, revisit before projects reach thousands.
- **One write-session pattern.** The project-level write dependency from Task 006 and the backlog item "immediate session for non-GET requests on SQLite" become one pattern used by every non-GET route.
- **`extra_fields` keys** have no length limit or NUL check; cover them with the shared text type (Task 008 item 2).

## Follow-ups from the Task 007 review

- **Lock object from `project_writer()`** (architect): stores declare that they hold the project lock with a constructor flag (`locked=True`). When a third store appears, `project_writer()` should yield a lock token that only it can create, and stores accept only that token.
- **Rename `ideas.check` → `verification`, and add the list index** (architect, coordinator; **assigned to Task 011**): `check` is a reserved word. Rename it in the migration that adds `assist_runs` / `assist_items` (design `outline-and-assist.md` §7, end), and add the index `(project_id, created_at, id)` on `ideas` in the same migration.

## Follow-ups from the Task 008 review (architect)

- **Test cleanup must not hit the wrong database:** the PostgreSQL cleanup fixture truncates every table with the append-only triggers disabled. Refuse to run unless the database name contains `test`.
- **Keys that always answer 403** are tried first on every call and fail over each time. When the workbench makes many calls, remember a recent 403 per credential for a few minutes and try it last.

## Follow-ups from the Task 013 review

- **Undo of an adoption that changed the anchor:** deleting every node of an adoption allows adopting the item again, but an adoption that also fixed the anchor (`fix_anchor`) or removed an open gap leaves that change in place. A future "undo adoption" feature should restore the anchor's earlier state too (the anchor-change check then passes again). In particular, if the first adoption replaced an open gap node, that gap is deleted and adopting again answers `assist.anchor_changed`; the undo must bring the gap back before "undo, then adopt again" is complete.

## To watch in the owner's trial (design §15)

- **Two-ended `bridge` with the author's own nodes between the ends:** adoption puts every new node after the start and before the existing nodes. If the trial shows options that only hold when the new nodes are interleaved with the existing ones, an option must be able to say where each new node goes relative to the existing nodes.

## Decisions after the Task 014 review (architect, 2026-12-07)

- **Side-line nodes may name the new figure:** yes; done in `enrich_cast` prompt v2 (PR #40).
- **Explicit order for unplaced nodes — goes into the `arrange` task (design step 5).** Add a nullable integer column to `outline_nodes` for the order of unplaced nodes (add-column-only migration, allocated with gaps like `position`); unplaced nodes are listed by it. Remove the two stopgaps it replaces: the microsecond `created_at` offsets in adoption (`_create_unplaced`) and the ordered ids in bundle import. The bundle format does not change. Because it has a migration, that task's Review line is "coordinator review, then architect final review".
- **Roster order for large projects** (Task 014 open question 2): later, prefer cards relevant to the anchor's span over creation order when a project has more than 300 characters and factions.
