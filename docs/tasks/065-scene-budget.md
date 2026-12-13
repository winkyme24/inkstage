# Task 065 — Scene cost estimates and budget confirmation

> 中文摘要：用同项目过去的用量与配置价格预估场景运行费用。在首次付费调用前检查预算，超额时请作者明确确认，并显示已知花费与未知调用数。

**Design:** S3b in [The scene workbench](../design/scene-workbench.md), sections 5, 13, 14 and 16. Requires Task 062.

**Review:** coordinator review, then architect final review (money).

## Scope

1. Count each run's planned calls and show a range from observed token rates and configured prices when available.
2. Check the shared scene budget at the start of a run and require a fresh, explicit confirmation if it has been reached.
3. Count known usage from every scene run, including concurrent and erased runs, and expose unknown costs separately.
4. Regenerate the API contract and test with the fake adapter.

## API behavior

- Each available size in `context-preview` can return an `estimate` with a
  range in USD, the measurement source and the number of sampled calls.
  Measurements are character counts paired with metered token quantities.
  Runs recorded before these counters were collected still count toward
  actual spend and provide no estimate samples.
- If a run reaches the scene limit, `409 scenes.budget_reached` returns the
  known spend, unknown call count, active run count, current limit, new limit
  and a confirmation. With a project budget of zero, the author is asked
  before each run and the proposed limit is null.
  Resubmit the same request with `budget_confirmation` after the author
  agrees. It expires after five minutes and must match the author's request,
  including its assist session id when present, prepared context and spend
  snapshot. Browser login sessions do not participate in the comparison.
  Repeating a used confirmation points to the already-started run.
- An in-flight call whose receipt has yet to arrive counts as unknown. The
  preview and budget check count erased runs and use known line costs even
  when some usage is unknown.

## Out of scope

Revise, continue and UI.
