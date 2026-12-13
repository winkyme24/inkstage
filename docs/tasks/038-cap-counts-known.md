# Task 038 — Count known costs toward spending caps

> 中文摘要：月度消费上限采用与用量汇总相同的已知费用。单次调用只要有已知费用，这部分就计入上限。月内仍有未知费用时，界面继续标明上限不可靠。

**Review:** Coordinator review, then architect final review (money).

## Scope

- Use the shared credential and UTC month totals for the cap check and its reliability flag.
- Clarify the cap rule in `AGENTS.md` and the server README.

## Tests

- Verify that a priced line can reach the cap even when another line has no price.
- Verify that unknown costs keep the cap marked as unreliable.
