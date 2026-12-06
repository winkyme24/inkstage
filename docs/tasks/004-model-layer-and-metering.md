# Task 004 — Model layer and metering

> 中文摘要：统一的模型层，只用用户自己的密钥。包括 Claude / OpenAI / 兼容接口 / 测试用假模型四种适配器（一次性返回和流式两种调用）、"能力 + 档位"到具体模型的解析、同一用户多把密钥之间的故障切换、价格表、每次调用的记录与用量流水、密钥月度上限，以及一个测试用的 playground 接口。本任务没有平台密钥池，没有 credit，没有预估和预留。

**Prerequisite:** Task 003 merged. **Read `AGENTS.md` first.**

## Goal

Every AI call goes through `app/ai/`, which resolves a model, picks one of the user's own credentials, calls the provider, and records what happened and what it cost. Text only; other capabilities are named but not implemented.

> **Check the provider documentation.** This file describes how provider usage fields behave as understood when it was written. Before implementing each adapter, read the provider's current API reference and follow it where it differs. Link the pages you used in the PR description.

## Scope

### 1. Types (`app/ai/types.py`)
- `Capability`: `text`, `image`, `audio`, `video`, `three_d`. Only `text` is implemented. Do not add stub methods for the others.
- `CallContext`: user, action id, project id (optional), role (optional string such as `review.logic`). Required by every call; there is no default.
- `TextRequest`: `system` (optional), `messages` (list of `{role, content}`), `max_tokens` (required), `temperature` (optional), `stop` (optional), `json_schema` (optional; an adapter that cannot honour it raises `NotSupported`), and a `cache` flag on the system block and on each message marking a stable prefix worth caching (adapters without prompt caching ignore it).
- `Usage`: `token_in` (**uncached** input), `token_cache_write`, `token_cache_read`, `token_out` (includes reasoning tokens), plus `token_reasoning` for information only (never priced separately).
- `TextResult`: `text`, `stop_reason` (`end` / `max_tokens` / `stop` / `refusal`), `usage` (`Usage` or `None` when the provider reported none), `provider_request_id`.

### 2. Adapters (`app/ai/providers/`)
One interface, async:
- `generate_text(request, credential) -> TextResult`
- `stream_text(request, credential) -> AsyncIterator[TextDelta | TextResult]` — deltas, then exactly one final `TextResult` carrying the usage.

Adapters:
- `anthropic` — official SDK, async client.
- `openai` — official SDK, async client. Use the API the current OpenAI documentation recommends for new text integrations and say which in the PR.
- `openai_compatible` — OpenAI SDK with `base_url`, Chat Completions, requesting usage in the final stream chunk.
- `fake` — deterministic, no network, configurable text, usage (including "none reported"), delays and failures of each error class. Used by all tests.

Rules for all adapters:
- **Normalise usage to the `Usage` definition above.** Providers differ on whether cached tokens are counted inside the input-token figure; `token_in` must never include tokens also reported as cache reads or writes. Cover each adapter's mapping with a test built from a realistic mocked response.
- SDK automatic retries are turned off (`max_retries=0`); the router decides. Timeout from `INKSTAGE_AI_TIMEOUT_SECONDS` (default 300).
- Never follow redirects to another host. Call `validate_outbound_url` (Task 003) before each request that uses a `base_url`.
- Map provider failures to these classes: `RateLimited`, `ProviderUnavailable` (5xx, connection errors), `Timeout`, `AuthFailed` (401/403), `InvalidRequest` (other 4xx, including context too long), `ContentRefused`.

### 3. Catalogue (`server/config/models.yaml`)
```yaml
tiers:
  text.fast:   [{provider: anthropic, model: "<fill in>"}, {provider: openai, model: "<fill in>"}]
  text.strong: [{provider: anthropic, model: "<fill in>"}, {provider: openai, model: "<fill in>"}]
roles:                      # optional; a role may reorder or replace the candidates of a tier
  review.logic:
    text.strong: [{provider: anthropic, model: "<fill in>"}]
```
Ship it as `models.example.yaml` with placeholders and a comment pointing to each provider's model list; the path comes from `INKSTAGE_MODELS_FILE`. Validate at startup.

**Resolution** of `(capability, tier, role?)` for a user gives an ordered list of `(credential, model)` pairs:
1. The user's `active` credentials whose `tier_models` names this tier, ordered by `priority`.
2. Then the catalogue candidates (role-specific list first if the role has one, then the tier's list), each paired with the user's `active` credentials for that provider, ordered by `priority`.
3. Duplicates removed. Revoked, `disabled` and `invalid` credentials never appear.

An empty list is the error `ai.no_credential_for_tier` (params: capability, tier, the providers that would satisfy it).

### 4. Pricing (`server/config/pricing.yaml`)
```yaml
anthropic:
  "<model id>": {token_in: "0", token_cache_write: "0", token_cache_read: "0", token_out: "0"}   # USD per 1,000,000
```
Ship `pricing.example.yaml` with placeholders and a comment telling the operator to copy current prices from each provider's pricing page; path from `INKSTAGE_PRICING_FILE`. Read at startup, read-only.

- Cost follows `AGENTS.md` rule 7 exactly.
- A model or unit with no price has **unknown** cost: `cost_nusd` is null on that line and the call's total is null. Never zero.

### 5. Actions, calls and usage (tables, with migration)
All three use `OwnedMixin` and are registered in the isolation suite.

| Table | Key fields |
| --- | --- |
| `actions` | id, owner_id, project_id (nullable), type (e.g. `playground`), status (`running`/`succeeded`/`failed`/`interrupted`), created_at, finished_at |
| `model_calls` | id, owner_id, action_id, project_id (nullable), attempt (1, 2, …), provider, model, credential_id, role (nullable), streamed (bool), status (`ok`/`error`/`aborted`), error_class (nullable), latency_ms, provider_request_id (nullable), created_at |
| `usage_events` | id, owner_id, call_id → model_calls, unit, quantity, unit_price_per_million (decimal string, nullable), cost_nusd (nullable), created_at |

- An **action** groups the calls of one thing the user did. `async with open_action(user, type, project_id) as action:` creates it as `running` and closes it as `succeeded` or `failed`. On startup, actions still `running` after `INKSTAGE_ACTION_STALE_MINUTES` (default 60) are marked `interrupted`.
- A **model call** row is inserted once, when the attempt finishes (success, error or abort). One row per attempt, so a failover produces several.
- **Usage events** are inserted with the call: one line per unit with a non-zero quantity. No lines when usage is unknown.
- `model_calls` and `usage_events` are append-only, enforced like the audit log (triggers on both databases and the ORM guard). `actions` only ever changes `status` and `finished_at`.
- Totals (cost per action, per month, per credential) are computed by query, not stored.
- Rule 1 applies: no prompt or response text in any of these tables or in logs.

### 6. Router (`app/ai/router.py`)
`ai.generate_text(ctx, capability, tier, request)` and `ai.stream_text(…)` are the only entry points for business code.

For each `(credential, model)` from the resolution, in order:
- Skip it if the credential is over its monthly cap (below).
- Call the adapter and record the attempt.
- `RateLimited`, `ProviderUnavailable`, `Timeout` → try the next pair.
- `AuthFailed` → set the credential's status to `invalid`, try the next pair.
- `InvalidRequest`, `ContentRefused` → stop and raise. Another key would fail the same way.
- When streaming, failover is only possible before the first delta has been sent. After that, an error ends the stream with an error event and the attempt is recorded as `error`.
- If the consumer stops reading, close the provider stream and record the attempt as `aborted`, with usage if the provider reported any.

If every pair is skipped or fails, raise `ai.all_credentials_failed` with the error class of each attempt (no provider messages, which may echo user content).

### 7. Monthly cap
- Before using a credential that has `monthly_cap_nusd`, sum `cost_nusd` of its usage in the current calendar month (UTC). At or above the cap, skip it.
- This is a best-effort brake: concurrent calls and the call that crosses the line can overshoot. Say so in the README.
- Calls with unknown cost do not count. `GET /api/me/credentials` gains a field `cap_unreliable: true` for a credential that has a cap and any unknown-cost usage this month.

### 8. API
- `POST /api/playground/generate` `{tier | (credential_id, model), prompt | messages, max_tokens, stream?}`.
  - Opens an action of type `playground`.
  - Non-streaming response: `{text, stop_reason, usage, cost_usd, action_id, call_id}`; `usage` and `cost_usd` are null when unknown.
  - `stream: true` → SSE with events `delta` `{text}`, `done` (same fields as above without `text`) and `error` (the error envelope).
  - `credential_id` must be the caller's own.
- `GET /api/me/usage/actions` (paginated; each with status, call count and total cost) and `GET /api/me/usage/actions/{id}` (its calls and usage lines).
- `GET /api/me/usage/summary?month=YYYY-MM` → totals per credential and per model.

## Tests required (fake adapter or mocked HTTP; no network)

- A call without a context cannot be made.
- Resolution: `tier_models` first; catalogue order; role override; priority; `disabled`, `invalid` and revoked keys excluded; empty result error.
- Failover: each error class behaves as specified; `AuthFailed` marks the credential `invalid`; streaming failover only before the first delta; abort recorded.
- Usage normalisation for the `anthropic`, `openai` and `openai_compatible` adapters from mocked responses with and without cached tokens, and with no usage at all.
- Cost: exact match with hand-computed values, including rounding at the nano-USD boundary; missing price gives null, not zero; the unit price is stored on the line.
- Append-only enforcement for `model_calls` and `usage_events` on both databases.
- Actions: closed correctly on success and on exception; stale ones marked `interrupted` at startup.
- Monthly cap: skipped at the cap; month boundary in UTC; `cap_unreliable`.
- Isolation: the three tables are in the registry; users see only their own usage.
- No content leak: after a call with a marker string in the prompt and in the fake response, the marker appears in no table and no captured log line.
- Playground: non-streaming and SSE; someone else's `credential_id` answers 404.

## Acceptance criteria

- With a real key added through `/api/me/credentials` and the two config files filled in, `POST /api/playground/generate` returns text, and the usage endpoints show the call with the right cost. Verified manually for at least one provider, streaming and non-streaming; steps documented in `server/README.md`.
- CI green on both databases.

## Out of scope

Platform key pool, credits, estimates, reservations, pricing or routing admin (backlog). Background runner for multi-call actions (backlog, with the first feature that needs it). Image, audio and video generation. Frontend and Docker.

## Addenda from the reviews of Tasks 002 and 003 (binding)

These come from the coordinator and architect reviews of PRs #7 and #8 and from `AGENTS.md` rules 3 and 5 as updated in PR #9. Where they differ from the sections above, they win.

1. **Owner-carrying keys** (`AGENTS.md` rule 3). `actions`, `model_calls` and `usage_events` each declare `UNIQUE (id, owner_id)`. Every reference to another owned table is a composite foreign key that includes `owner_id`:
   - `model_calls (action_id, owner_id) → actions (id, owner_id)`
   - `model_calls (credential_id, owner_id) → credentials (id, owner_id)`
   - `usage_events (call_id, owner_id) → model_calls (id, owner_id)`
   - `actions` / `model_calls (project_id, owner_id) → projects (id, owner_id)` where `project_id` is set (a nullable composite key is fine on both engines).
   The metadata tests added in Task 003 must pass for the new tables.
2. **One append-only mechanism** (`AGENTS.md` rule 5). Task 002's trigger SQL is inline in migration `0002`. Extract it first into a migration helper that takes a table name (for example `append_only(table)` / `drop_append_only(table)`), keep `0002`'s behaviour unchanged, and use it for `model_calls` and `usage_events`. Tests on both new tables: `UPDATE`, `DELETE`, SQLite `INSERT OR REPLACE` / `REPLACE`, PostgreSQL `TRUNCATE` and `INSERT … ON CONFLICT DO UPDATE` are rejected and leave the row unchanged. Task 006 will reuse the same helper.
3. **Writes go through the repository.** The unit-of-work guard from Task 003 rejects `session.add` / `session.delete` of owned objects outside `unscoped(...)`. Record actions, calls and usage through `OwnedRepository` (or a subclass). The stale-action sweep at startup is the one place that may run `unscoped("mark stale actions interrupted")`.
4. **Call-time outbound checks.** Before each request with a `base_url`:
   - call `validate_outbound_url` again, and **connect only to an address that passed validation** (resolve, validate every answer, then pin the connection to a validated address while keeping the original host for TLS and the `Host` header), so a DNS answer that changes between check and connect cannot reach a private address;
   - do not follow redirects;
   - keep a test that 6to4 (`2002::/16`), NAT64 (`64:ff9b::/96`) and Teredo forms embedding a private IPv4 address are rejected, so a Python upgrade cannot change it silently.
5. **Two fixes to `validate_outbound_url` itself** (it is shared by save time and call time):
   - block link-local addresses (`169.254.0.0/16`, `fe80::/10`) **even when** `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`;
   - resolve DNS with a timeout (setting `INKSTAGE_DNS_TIMEOUT_SECONDS`, default 5); a timeout is an invalid URL.
6. **SQLite write contention.** Calls finish concurrently (streams, failover), and SQLite can refuse a deferred transaction's read-to-write upgrade with "database is locked". Choose either `BEGIN IMMEDIATE` for transactions that write, or a bounded retry on that specific error, implement it in `app/db/session.py`, add a test with concurrent writers on SQLite, and explain the choice under **Open questions** for the architect.
7. **`openai_compatible` uses Chat Completions**, as stated in §2 — not the Responses API — because the common compatible providers (DeepSeek, xAI, Google's compatibility endpoint) support Chat Completions.

Not in this task (backlog): binding ciphertext to its row, rejecting caps with more than nine decimals, trimming whitespace from pasted keys.
