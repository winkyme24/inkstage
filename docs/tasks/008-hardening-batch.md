# Task 008 — Hardening batch (review follow-ups, no migration)

> 中文摘要：把前几轮审查留下的小修补打包成一个任务：PostgreSQL 测试提速到一分钟内、用户输入文本统一拒绝 NUL 字符、密钥前后空格、额度精度、DNS 超时、私网放行时仍挡链路本地地址、403 不判死密钥、全部密钥被跳过时给出单独的错误。不加表、不加迁移，可以和 Task 006、007 并行。

**Prerequisite:** Task 006 merged. Independent of Tasks 007, 009 and 010. **Adds no migration.** If Task 009 or 010 merges first, convert their text fields to the shared type too. Read `AGENTS.md` first.

**Review:** touches credentials and outbound network rules → coordinator review, then architect final review (`docs/workflow.md` rule 2).

## Goal

Close the small follow-ups from the Task 003–006 reviews in one PR, and bring the test suite back under one minute on PostgreSQL before Tasks 006–007 add more generated tests.

## Scope

Each item is its own commit. If an item turns out to be done already, add the missing test and say so in the PR.

1. **PostgreSQL suite under one minute.** Measure first and put the before/after times in the PR. Likely causes: migrating a fresh schema per test, argon2 cost in fixtures. Allowed fixes: one migrated schema per session with truncation or transaction rollback between tests; a cheap argon2 setting **in tests only**; `pytest-xdist` if the database fixtures support it. Tests must stay independent of order.
2. **One text type for user-entered strings.** A shared Pydantic type that rejects `\x00` (and other C0 control characters except tab, line feed, carriage return) with `validation_failed`, used for every user-entered string in request models (project name, rule text, credential label, entity fields, `extra_fields` keys and values, …); keys of `extra_fields` also get a length limit of 100. Test: a NUL in a project name is a 422 on both engines, not a 500.
3. **Pasted keys with whitespace:** strip leading and trailing whitespace from a credential key on create.
4. **Cap precision:** a `monthly_cap_usd` with more than nine decimal places is `validation_failed`, not rounded.
5. **DNS timeout at save time:** `base_url` validation on create/update resolves with the same timeout as call time; a timeout makes the URL invalid.
6. **Link-local under the override:** with `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`, `169.254.0.0/16` and `fe80::/10` are still refused, at save time and at call time.
7. **403 is not a dead key:** only 401 marks a credential `invalid`; 403 fails over without invalidating.
8. **Every key skipped:** when no credential was tried (all over cap or disabled), return a distinct error (`ai.no_usable_credentials`) instead of `ai.all_credentials_failed` with an empty list. Locale keys in both languages.

## Tests required

One test per item above, on both engines where the database is involved. Existing tests keep passing.

## Acceptance criteria

- PostgreSQL suite under 60 s in CI (state the number); SQLite not slower than before.
- No migration, no new table; `alembic check` passes.

## Out of scope

Binding ciphertext to its row (needs a data migration of stored keys; separate task). Lockout and login rate limiting (deployment task). Pinned address fallback, outbound proxy, client pooling (later, with the workbench).
