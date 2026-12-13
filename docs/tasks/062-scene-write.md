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
