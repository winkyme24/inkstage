# Task 101 — The router behind `Payer` (Y1)

> 中文摘要：模型调用按操作选择付费方，由核心继续负责路由和计量。付费方提供密钥，只接收记账所需的数据。个人版继续使用自己的密钥，行为保持原样。

**Review:** Coordinator review, then architect final review.

## Goal

Implement Y1 of [the extension design](../design/extension-points.md#15-the-payer-as-tasks), following section 3.

## Scope

- Add the `Payer` protocol and `Extension.payers()` with extension API 3. Use the existing credential machinery for `own_keys` and resolve candidates through payer slots.
- Select a payer at action creation. Accept an optional payer on action-start requests and list available payers at `GET /api/payers`. The client remembers the choice.
- Record the payer and hook failures on the action. Preserve the call and pending ledgers, adding the slot reference for calls made without a stored credential.
- Open, settle and close in the core transactions. Isolate failures in settlement and close with savepoints. Route all action endings through one function.
- Exercise the interface with the sample extension's owned ledger and in-memory credentials.

## Tests and acceptance

- Keep existing router, metering, cap, budget, recovery and estimate tests passing. Check that OpenAPI changes only for payer selection and discovery.
- Test refusal, payer selection without fallback, named-credential rejection, and credential and text isolation. Check the owned ledger in the isolation and completeness suites.
- Check settlement of successful, failed and abandoned attempts, and close on all action endings, including restart. Verify rollback of failing hooks and preservation of core records on SQLite and PostgreSQL.
- Upgrade a database with existing calls, usage lines and pending attempts on both databases, using `batch_foreign_keys`. Verify append-only protections and run `alembic check`.

## Out of scope

Y2 estimates, ceilings, budgets and dollar totals, Y3 replacement and usage screens, and A1 routing avoidance. Y2 limits the per-scene budget confirmation and dollar totals to `own_keys`. Y3 shows token counts and the payer's amount for other payers.
