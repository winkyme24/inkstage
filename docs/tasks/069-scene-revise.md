# Task 069 — Revise and continue scenes

> 中文摘要：用已存版本或当前草稿修订和续写场景。续写完整保留原文，修订和续写都另存候选版本，沿用费用预估、预算确认和中断保存。

**Design:** S4 in [The scene workbench](../design/scene-workbench.md), sections 4, 6, 13, 14, 16 and the appendix. Requires Tasks 062 and 065.

**Review:** coordinator review.

## Scope

1. Enable `scene_revise` and `scene_continue` through the existing scene runner and use the versioned appendix prompts.
2. Save a draft base as a version before dispatch. Attach the base as the parent of the resulting candidate.
3. Preserve the entire base of a continuation, the writer's remarks and the qualifying text of interrupted calls.
4. Apply the existing context preview, estimates, budget confirmation, metering and isolation to both tools.
5. Regenerate the API contract.

## Out of scope

Workbench UI and paragraph diff display.
