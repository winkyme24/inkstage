# Task 079 — Book contents, layout and export

> 中文摘要：按正文阅读顺序查看卷、章与场，调整章首、并章与收录标记。排版与标记按版本保存，导出前先核对报告，移动、删除或恢复场后说明卷章的变化并提供处理入口。

**Prerequisites:** F-T1 of [Text outputs](../design/text-outputs.md), Task 068, the writing workbench and the shared draft editor.

**Review:** Coordinator review.

## Screen contract

- Register `/p/:project/book` and place the `book:navigation` project entry after the writing workbench.
- Use the `book` locale namespace, the shared versioned draft editor, conflict dialog and a grouping notice shared with the workbench and trash.
- Use the account output registry and project keys under `outputs` for book layout and report data.

## Scope

1. Present the book as a table of contents, with marks in words and controls on the active scene. Keep large contents lists navigable.
2. Edit layout settings and marks with revision checks and drafts. Refresh after a scene move, deletion or restoration, with a notice that names the affected grouping and offers an action.
3. Put the report before export. Use the output registry for formats and the server's attachment name for the downloaded book.
