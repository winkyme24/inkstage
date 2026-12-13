# Task 062 — Scene approaches and writing runs

> 中文摘要：复用辅助运行机制生成场景写法和正文候选，在轮询中显示正在到达的文字，并保存已完成或中断的版本。每个版本关联该次调用的费用，生成过程不改动作者的草稿与选择。

**Design:** S3a in [The scene workbench](../design/scene-workbench.md). Requires Task 059.

**Review:** coordinator review, then architect final review (money and prompts).

## Scope

1. Use the versioned appendix prompts for approaches and writing through the existing assist runner.
2. Poll text during writing, keep completed versions, and preserve qualifying partial text on cancellation, failure and orderly shutdown.
3. Record usage and per-version cost, keeping unfinished output usage unknown when the provider supplied no final count.
4. Regenerate the API contract, update the README privacy sentence, and record sizes measured on an invented scene using the fake adapter.

## Out of scope

Cost estimates and the scene budget confirmation (S3b), revise and continue (S4), and UI.

## Fake-adapter measurement

The invented scene includes a chosen earlier scene, one style sample and a scene note. The captured planning request contains 2,579 characters. For either context size, each of the two writer variants has 6,220 shared characters and 496 call-specific characters, for 6,716 total. The four cache marks and shared text match across both variants, even when the author edits the scene during the first call. These are measured characters from the test request. Token counts and prices in the fixture are synthetic.

## Restart

Each scene call records provider and attempt metadata before dispatch. A restart marks a pending attempt with no receipt as unknown and keeps committed receipts and versions. A crash just before dispatch may leave a conservative unknown entry. The uncommitted text buffer is kept in memory during normal operation.
