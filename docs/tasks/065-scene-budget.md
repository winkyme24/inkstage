# Task 065 — Scene cost estimates and budget confirmation

> 中文摘要：用同项目过去的用量与配置价格预估场景运行费用。在首次付费调用前检查预算，超额时请作者明确确认，并显示已知花费与未知调用数。

**Design:** S3b in [The scene workbench](../design/scene-workbench.md), sections 5, 13, 14 and 16. Requires Task 062.

**Review:** coordinator review, then architect final review (money).

## Scope

1. Count each run's planned calls and show a range from observed token rates and configured prices when available.
2. Check the shared scene budget at the start of a run and require a fresh, explicit confirmation if it has been reached.
3. Count known usage from every scene run, including concurrent and erased runs, and expose unknown costs separately.
4. Regenerate the API contract and test with the fake adapter.

## Out of scope

Revise, continue and UI.
