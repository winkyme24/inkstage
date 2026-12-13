# Task 048 — Scene workbench tables and stores

> 中文摘要：为场景工作台建立场景、演员表、大纲链接、不可改写的文本版本和工作稿。保留作者已写或选留的文本，支持旧项目包导入，并让大纲采纳与撤销识别场景引用。

**Design:** S1a in [The scene workbench](../design/scene-workbench.md), especially D3, D5 and sections 7–9 and 16.

**Review:** coordinator review, then architect final review.

## Scope

1. Add the five owned scene tables and migration. Implement the scene, cast, node link, version and draft stores with all five saving moments, origin, erasure and an immutability guard.
2. Export version 2 project bundles and import versions 1 and 2. Preserve the author's text and report omissions and unmapped references.
3. Protect scene references in adoption and undo, with guard tests. Update the two design documents named in section 7.

## Tests required

Cover the S1a cases in section 16, random sequences against a simple model, migration upgrade and downgrade on SQLite and PostgreSQL, isolation, and old and new bundles.

## Out of scope

Scene routes, Markdown assembly, context assembly, model runs and UI.
