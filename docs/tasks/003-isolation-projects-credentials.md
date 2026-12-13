# Task 003 — Data isolation, projects and credentials

> 中文摘要：数据按用户隔离的统一机制（每张用户数据表都带 owner_id，统一仓储基类，加一道"漏了就报错"的保险），最小的项目增删改查，以及用户自带 API 密钥的加密存储、主密钥轮换和 base_url 安全校验。本任务只有用户自己的密钥，没有平台密钥池。

**Prerequisite:** Task 002 merged. **Read `AGENTS.md` first.**

## Goal

The isolation mechanism every later table will use, proven on two real resources: projects and credentials.

## Scope

### 1. Ownership scoping (`app/core/ownership.py`)
- `OwnedMixin`: `owner_id` → `users.id`, non-null, indexed.
- `OwnedRepository[Model]`: `get`, `list` (paginated), `create`, `update`, and `soft_delete` where the model supports it. Every statement is filtered by the current user's id and marked with the execution option `owner_scope`.
- **Guard:** a `do_orm_execute` listener that raises if a top-level `SELECT`, `UPDATE` or `DELETE` touches an `OwnedMixin` entity without `owner_scope`. Skip relationship and column loads. The only escape is `unscoped(reason: str)`, for the CLI and for aggregate reports that expose no content (for example global usage totals); nothing in `app/api/` may use it in this task.
- A record owned by someone else behaves exactly like a missing one: 404 with `not_found`.

### 2. Isolation test suite (`tests/isolation/`)
- A registry mapping each owned model to a factory and its routes.
- A test that discovers every mapped class using `OwnedMixin` and fails if one is not in the registry.
- For each registered model, generated tests: user B cannot list, read, update or delete user A's records, and gets 404.

### 3. Projects

| Table | Key fields |
| --- | --- |
| `projects` | id, owner_id, name, writing_language (BCP 47 tag, e.g. `zh-Hans`, `en`), created_at, updated_at, deleted_at (nullable) |

- `GET /api/projects` (paginated, excludes deleted), `POST`, `GET /api/projects/{id}`, `PATCH` (name, writing_language), `DELETE` (soft delete: sets `deleted_at`; a deleted project answers 404).
- Story fields come with the story-layer design (backlog). Do not add any now.

### 4. Credentials

| Table | Key fields |
| --- | --- |
| `credentials` | id, owner_id, provider (`anthropic`/`openai`/`openai_compatible`), label, base_url (nullable), encrypted_key (nullable once revoked), key_last4, tier_models (JSON, nullable), priority (int, default 0), monthly_cap_nusd (nullable), status (`active`/`disabled`/`invalid`), created_at, revoked_at (nullable) |

- `tier_models` lets a user say which model this key should serve for a tier, e.g. `{"text.fast": "some-model-id", "text.strong": "other-model-id"}`. It is how `openai_compatible` keys, whose model names the catalogue cannot know, become usable. Validate the keys (`<capability>.<tier>`); the values are free text.
- `priority`: lower numbers are tried first when a user has several usable keys.
- `status`: `disabled` is set by the user; `invalid` will be set by the model layer when the provider rejects the key (Task 004).
- Labels are unique per owner among non-revoked credentials (service-level check).

Endpoints, own keys only:
- `GET /api/me/credentials`
- `POST /api/me/credentials` `{provider, label, key, base_url?, tier_models?, priority?, monthly_cap_usd?}`
- `PATCH /api/me/credentials/{id}` — label, status (`active`/`disabled`), tier_models, priority, monthly_cap_usd. The key itself cannot be edited; add a new credential instead.
- `DELETE /api/me/credentials/{id}` — **revoke**: wipe `encrypted_key`, set `revoked_at`. Revoked credentials are not listed and answer 404.

Responses show the masked key only (`…` + `key_last4`). `key_last4` is stored only for keys of 12 characters or more, otherwise empty. `monthly_cap_usd` is a decimal string in the API and nano-USD in the database.

### 5. Encryption (`app/core/crypto.py`)
- Setting `INKSTAGE_MASTER_KEYS`: comma-separated Fernet keys, first is primary. Use `cryptography`'s `MultiFernet`. The server refuses to start, with a clear message, if the setting is missing or a key is malformed.
- The credentials service decrypts stored keys for model calls and checks whether the stored keys are readable for credential responses. Plaintext keys are never returned to the client.
- CLI: `generate-master-key` (prints a new key) and `rotate-master-keys` (re-encrypts every credential with the primary key, so old keys can then be removed from the setting). Document the rotation steps in `server/README.md`.

### 6. `base_url` validation (`app/core/net.py`)
- `validate_outbound_url(url)`: scheme must be `https`; resolve the host and reject loopback, private, link-local, multicast and reserved addresses (IPv4 and IPv6).
- With `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true` (default `false`), `http` and private addresses are allowed, for self-hosters running local models.
- Called when a credential is saved. Task 004 calls it again before each request, because DNS can change.
- `base_url` is required for `openai_compatible` and forbidden for the other two providers.

## Tests required

- The guard raises on an unscoped query against an owned model and allows scoped ones and `unscoped(reason)`.
- Registry completeness and the generated isolation tests for projects and credentials.
- Projects: CRUD; soft delete hides the project; pagination.
- Credentials: ciphertext differs from plaintext; no response ever contains plaintext or ciphertext; masking, including short keys; revoke wipes the ciphertext and keeps the row; duplicate label refused; `tier_models` validation; cap round-trips through the decimal-string API exactly.
- Encryption: round trip; a credential encrypted with an older key still decrypts; `rotate-master-keys` re-encrypts so that only the primary key is needed; startup fails without keys.
- URL validation: `http`, `localhost`, `127.0.0.1`, `10.x`, `169.254.169.254`, `[::1]` and a hostname resolving to a private address are rejected (mock DNS); all allowed with the override.

## Acceptance criteria

- A logged-in user can create a project and add, list, disable and revoke a key; a second user sees none of it.
- CI green on both databases.

## Out of scope

Platform-owned credentials and any credential sharing (backlog: platform pool). Calling providers (Task 004).
