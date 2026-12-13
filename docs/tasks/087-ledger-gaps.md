# Task 087 — Close gaps in the model-call ledger

> 中文摘要：所有模型请求发出前先登记调用，完成后保存用量与费用。重启时将未完成的调用结算为未知费用。数据库长时间繁忙后仍保存已收到的用量，并保留项目删除前已收到的付费方案。

**Review:** Coordinator review, then architect final review for money.

## Scope

- Use one metering path in `app/ai/` for every attempt, including scene tools, outline tools, playground calls, and credential tests. Commit the attempt in a short transaction before sending the request, release the connection for the call, and finish the attempt afterwards. Recover unfinished attempts as unknown on startup. Recovery and database waits never send a provider request again.
- Keep provider-reported usage in memory through the database wait and save it once writes resume, including after three minutes. Preserve append-only call and usage history and exact totals.
- Show open attempts alongside known costs and completed calls with unknown cost. Identify open attempts in usage details and keep them out of the credential cap reliability warning. On startup, interrupt orphaned playground and key-test actions even if the crash left no open attempt.
- Reject raw engine access through session factories in API and service code, and reject nested request write sessions. Enforce read-only read transactions on PostgreSQL as well as SQLite.
- Save paid planning approaches received before project deletion, including when metering is waiting on the database. Describe the disposition of an in-progress prose version in the scene workbench design.

## Verification

- Use fake providers to exercise the dispatch, settlement, startup recovery, prolonged database waits, and the deletion race. Check isolation, transaction boundaries, and migration behavior on SQLite and PostgreSQL.
- Verify the ledger counts an interrupted attempt exactly once and preserves reported token quantities and cost after a prolonged wait.

## References

- [Session handling and money review](https://github.com/winkyme24/inkstage/pull/125)
- [Project deletion and paid approaches review](https://github.com/winkyme24/inkstage/pull/123)

## Follow-up after the money review

- Settle abandoned attempts when an action closes. Project deletion can end the action while its producer is still saving provider usage. Count that open attempt as unknown immediately and let the producer settle it before falling back to an unknown ledger entry.
- Show when the monthly cap is checked. Confirm that a failed settlement becomes unknown without a restart on both databases.
