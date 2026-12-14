# Task 103 — Estimate and ceiling (Y2)

> 中文摘要：核心在操作开始时估算模型调用费用并计算上限。会预占的付费方按上限预占，核心在每次发出请求前核对剩余额度。个人版使用自己的密钥时，仍沿用现有的估算、预算和用量显示。

**Review:** Coordinator review, then architect final review.

## Goal

Implement Y2 of [the extension design](../design/extension-points.md#y2--estimate-and-ceiling-backend), following sections 3.4–3.6 and the final review of [PR #163](https://github.com/winkyme24/inkstage/pull/163).

## Scope

- Plan every operation in the design table. Estimate from request sizes, adapter framing allowances, eligible catalogue prices, output limits and prior measurements. Size outline requests at start and check the request again at dispatch.
- Pass the estimate to `open`. Raise the extension API to 5 after the identity services took API 4. Installed payers now receive an estimate with reservation semantics and new settlement fields through `Extension.payers()`.
- Store the action and call bounds. Under the action lock, check project availability and account for settled, pending and potentially billed unknown attempts before dispatch. Skip unpriced and unbounded pairs for reserving payers. Record over-reported usage as reported and stop later dispatches.
- Report whether an attempt may have been billed. Give extensions an action lifecycle entry and an owner-scoped way to read their records for manual reconciliation after `payer_error`.
- Expose payer quotes and amounts on backend responses. Keep the existing `own_keys` responses, and limit dollar totals to `own_keys` and the scene budget confirmation to non-reserving payers.

## Tests and acceptance

- Cover every model operation with maximum bounded usage. Compare expected cost and ceiling for invented Chinese text at standard and wide context sizes using shipped prices.
- Exercise random request sizes, extra calls, growing context, charged failures, unsent cancellation, unknown usage, provider over-reporting, concurrent admission and project deletion. Check that guard refusals leave no new pending row and that the changed-context message is translated.
- Verify byte-identical `own_keys` estimate, preview, budget and usage responses, payer-aware usage and budgets, reconciliation isolation, and unchanged append-only protections.
- Run the SQLite and PostgreSQL suites and migration checks on populated databases.

## Out of scope

Y3 payer replacement and frontend changes, A1 routing avoidance, and automatic reconciliation.
