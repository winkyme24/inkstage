# Task 002 — Model layer, routing and metering

> 中文摘要：统一的模型层。包括 Claude / OpenAI / 兼容接口 / 测试用假模型四种适配器；按"用户自己的密钥优先、平台密钥池兜底"的路由与故障切换；价格表与 credit 倍率配置；每次调用都记录用量流水；credit 只增不删的账本；"动作"预估与结算；一个用来测试调用的 playground 接口。

**Prerequisite:** Task 001 merged. **Read `AGENTS.md` first.**

## Goal

Every AI call in Inkstage goes through one model layer that picks a credential, calls the provider, meters the usage, and settles cost and credits per **action**. This task ships text generation only, with interfaces ready for image, audio and video.

## Scope

### 1. Provider adapters (`app/models_layer/providers/`)
- A common interface, e.g. `ProviderAdapter.generate_text(request) -> TextResult` where `TextResult` includes the text and exact usage (input tokens, output tokens, cached tokens if reported).
- Declare capabilities per adapter: `text` now; `image`, `audio`, `video`, `3d` reserved as interface methods that raise `NotSupported`.
- Adapters: `anthropic` (official `anthropic` SDK), `openai` (official `openai` SDK), `openai_compatible` (OpenAI SDK with `base_url`), and `fake` (deterministic, no network, configurable usage numbers and failures — used by all tests).
- Read usage numbers from the provider response; never estimate them after the fact.

### 2. Model catalogue and tiers (`config/models.yaml`)
- Business code asks for a **capability + tier**, e.g. `("text", "strong")`, `("text", "fast")`, `("text", "review")`.
- The catalogue maps each tier to a provider + model ID, editable without code changes. Ship an example file; model IDs are placeholders the operator fills in, with a comment pointing to each provider's model list.
- Per-role model preference is configurable (e.g. logic and aesthetic review prefer Anthropic), used later by the AI crew.

### 3. Routing and failover (`app/models_layer/router.py`)
- Credential selection order: (1) the user's own enabled credentials for that provider; (2) if none, platform-pool credentials the user is allowed to use.
- Platform pool supports **weights** (percentage split) and **assignments** (a user or user group restricted to specific credentials); assignments override weights. Store routing rules in the database (`routing_rules` table) with an admin API guarded by `manage_platform_credentials`.
- On provider error, rate limit, or a credential reaching its `monthly_cap_usd`, try the next eligible credential; record a warning event. If none remain, fail with a translated error.

### 4. Pricing and credits (`config/pricing.yaml`)
- Price per unit per model, as `Decimal` strings: `token_in`, `token_out`, `token_cached`, and reserved units `image`, `second`. Ship an example file with placeholder values and a comment telling the operator to copy current prices from each provider's pricing page. Never hard-code prices in code.
- `credit_multiplier` (default `1`) and `credits_per_usd`.
- Admin API to view/update pricing (permission `manage_pricing`), written to the database so it survives restarts; config file values are the seed.

### 5. Actions, usage events and the credit ledger
New tables (with Alembic migration):

| Table | Key fields |
| --- | --- |
| `actions` | id, user_id, project_id (nullable), type (e.g. `playground`, later `scene.run`), status (`pending`/`running`/`settled`/`failed`), estimate_usd_low/high, reserved_credits, final_cost_usd, final_credits, created_at, settled_at |
| `usage_events` | id, action_id, user_id, project_id, provider, model, credential_id, billed_to (`user_key`/`platform`), unit, quantity, cost_usd, credits, created_at |
| `credit_ledger` | id, user_id, delta (Decimal, signed), reason (`topup`/`adjustment`/`reserve`/`release`/`charge`), action_id (nullable), actor_id (nullable), note, created_at |

- Balance = sum of the user's ledger entries. No mutable balance column (or, if cached, always derived and verified in tests).
- Ledger is append-only, like the audit log.
- **Call context is mandatory**: the model layer refuses any call without user + action.
- **Action lifecycle:** `estimate` → if billed to the platform pool, `reserve` credits (fail with a translated error if the balance is insufficient) → run calls (each writes a usage event) → `settle`: charge the actual credits, release the unused reservation. Calls on the user's own key record cost but reserve/charge **zero** credits.
- Credit top-up / adjustment API: `POST /api/admin/users/{id}/credits` with the hierarchy rules from Task 001 (no self top-up except `admin`; operator per-transaction cap from config); writes both a ledger entry and an audit entry.

### 6. Monthly caps
- Per credential: sum of `cost_usd` for the current calendar month (UTC). Reaching the cap marks the credential exhausted for routing until the month rolls over.
- Per user: optional "single action spending alert" threshold stored on the user; exceeding it is flagged in the action result (no blocking yet).

### 7. API
- `POST /api/playground/generate` `{capability, tier | provider+model, prompt, max_tokens}` → `{text, usage, cost_usd, credits, billed_to, action_id}`. For testing the setup end to end.
- `GET /api/me/usage` (paginated usage events and actions, own only), `GET /api/me/credits` (balance + ledger).
- `GET /api/admin/usage` (global, filterable by user/provider/model/credential/action type; `view_global_usage`).

## Tests required (fake adapter only, no network)

- Call without context is rejected.
- Routing: own key preferred; platform fallback; weights respected statistically over many calls with a seeded RNG; assignment overrides weights; failover on error, rate limit and cap.
- Metering: usage events match adapter-reported usage; cost math with `Decimal` exactly matches hand-computed values; multiplier applied.
- Credits: reserve/charge/release balance correct; insufficient balance blocks the action; own-key calls charge zero credits; ledger and usage are append-only.
- Isolation: users see only their own usage, actions and ledger.
- Permissions: pricing and routing admin endpoints per policy; credit top-up hierarchy and operator cap; audit entries written.
- The real `anthropic`/`openai` adapters are covered with mocked HTTP responses (no network).

## Acceptance criteria

- With a real key added via `/api/me/credentials`, `POST /api/playground/generate` returns text and a correct usage record (verified manually; document the steps in `server/README.md`).
- CI green; all tests use the fake adapter or mocked HTTP.

## Out of scope

Frontend and Docker (Task 003). AI crew, scenes and review (later tasks). Image/audio/video generation (interfaces only).
