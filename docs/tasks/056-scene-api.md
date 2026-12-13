# Task 056 — Scene workbench API and Markdown export

> 中文摘要：为场景、版本与工作稿提供接口。选择、替换和解决双窗口冲突时保留作者的文本；删除后可恢复，擦除需单独执行。Markdown 按阅读顺序导出选用文本，并报告未选用、未排位、有工作稿差异或未写完的场景。

**Design:** S1b in [The scene workbench](../design/scene-workbench.md), sections 7–9, 13 and 16. Requires Task 048.

**Review:** coordinator review, then architect final review.

## Scope

1. Add typed routes for scene plans, reading order, draft saves and replacements, history, choice, conflict resolution, deletion, restore and erasure. Return scene links from outline reads.
2. Report assembly omissions without prose and export the chosen text in Markdown for a whole project or selected scenes.
3. Register and test ownership isolation for each route. Regenerate the committed OpenAPI and TypeScript files and translate all new labels and errors.

## Tests required

Cover stale edits, both conflict choices, draft preservation, restore and erasure, the four assembly cases, Markdown scope and order, and cross-owner and cross-project isolation.

## Out of scope

Writing settings routes and context assembly (S2), generation, and scene workbench UI.
