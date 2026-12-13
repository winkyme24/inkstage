# Task 024 — Credential repair and pricing status

> 中文摘要：允许替换模型密钥并恢复失效的凭据。路由会跳过无法解密的凭据，列表会标记这些凭据，并分别显示快速和高质量模型是否同时配置了输入和输出价格。

**Design:** B5 in [frontend design](../design/frontend.md), sections 4.5, 7, 9.4 and 13.

**Review:** coordinator review, then architect final review (credentials).

## Scope

1. **Replace a stored key (G10).** Accept `key` on credential PATCH. Apply the same validation, trimming and Fernet encryption as create, and update the masked suffix. Replacement alone restores an invalid credential to active and preserves a disabled credential's status. An explicit status can still be supplied. Revoked credentials return 404. The base URL is immutable.
2. **Handle unreadable keys (G11).** The credentials list reports `unreadable` for keys the configured master key ring cannot decrypt. The router skips those keys before any provider attempt and counts them in `ai.no_usable_credentials` when no credential is usable. Keep existing retry boundaries for provider requests.
3. **Show configured prices (G6).** The credentials list reports `priced` for `text.fast` and `text.strong`. A tier requires a configured model price for both input and output tokens. Missing models and empty or partial price maps count as unpriced.

## Tests required

- Check trimming, encryption with the configured master key ring, masked suffix, status transitions and immutable base URLs. Exercise owner isolation and verify that responses, logs and audit entries contain no plaintext key.
- Simulate a lost master key. Verify list flags, fallback to a working key, the error when all eligible keys are unreadable, and repair or revocation. Exercise one-shot and streaming routing with fake adapters and preserve the no-retry rule for uncertain outcomes.
- Cover complete, empty and partial prices, including explicitly configured zero prices.

## Acceptance criteria

Run Ruff lint and format checks, mypy and tests before opening the PR. CI passes on SQLite and PostgreSQL.

## Out of scope

Presets, other routing changes, UI and migrations.
