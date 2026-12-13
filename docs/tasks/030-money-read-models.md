# Task 030 — Money read models

> 中文摘要：在用量页提供按月汇总的已知费用和费用未知的调用次数，并显示已撤销凭据的标签。辅助运行列表显示费用和锚点当前的标题，找不到锚点时返回空值。

**Design:** B2 in [frontend design](../design/frontend.md), sections 4.6, 7 and 13.

**Review:** coordinator review, then architect final review (money).

## Scope

1. **Monthly usage (G5b).** Add the grand total and credential labels to the monthly summary, including labels for revoked credentials.
2. **Run history (G13).** Add the run detail's three cost fields and the current anchor title to run list entries. Resolve anchor titles through the owner-scoped repository.
3. Aggregate costs in SQL using exact integer arithmetic and batch reads. Regenerate the committed web API files.

## Tests required

- Cover known and unknown costs, mixed totals, large sums, zero-priced calls, revoked credentials and erased runs.
- Cover current and deleted anchors, spans, the whole outline, UTC month boundaries and owner isolation.
- Run backend and web checks. CI must pass on both SQLite and PostgreSQL.

## Out of scope

Migrations, changes to metering writes, and frontend screens.

## Open questions

- Displayed totals include priced lines from partly known calls. The monthly cap still sums only fully priced calls with complete usage. The architect will decide whether the cap should use the same rule.
