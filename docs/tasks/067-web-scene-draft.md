# Task 067 — Working draft and scene history (F-S1)

> 中文摘要：在「正文」里写工作稿、存为一版、查看历史并选定正文。两个窗口各有修改时并排阅读，两种处理方式都保留另一份文字。作者可以删除场并放回，确认后也可以永久抹掉。脉络显示已关联的场并提供起笔入口，Markdown 导出前显示汇编报告。

**Prerequisites:** F-S0, F6, F7 and S1b. Follow [scene workbench](../design/scene-workbench.md), sections 6–9, 12, 14 and 16, and the [visual specification](../design/visual.md).

**Review:** Coordinator review, followed by a second review focused on loss of text.

## Routes and navigation

| Registered pattern | Navigation area | Order | Label key |
| --- | --- | ---: | --- |
| `/p/:project/scenes/:scene?` | project | 11 | `scenes:navigation` |
| `/p/:project` | project | 10 | `outline:navigation` |

Extend the existing routes. The draft, history and deleted scenes stay within the scene workbench. The outline links into that workbench. Use the `scenes` and `outline` locale namespaces.

Use the shared draft store and `useDraftedRecord`, conflict and confirmation dialogs, fields, collection and editor layout. Extend `features/scenes/keys.ts` under `keys.projectData(projectId, "scenes", ...)` with draft, versions, version detail, deleted list and assembly keys. The outline retains its own `outline` key family.

## Scope

1. Keep a versioned working draft starting at revision zero. Save pending text before any dependent action, freeze background saves while a dialog is open, and archive the other text when resolving either side of a conflict. Preserve the author's text through paste, reload, sign-in expiry and retry.
2. Save as a version, choose or clear the chosen text, read history, edit version notes, and start the draft from a saved version. Show whether the working draft differs and whether the chosen text is unfinished. Warn before saving text longer than the 30,000-character limit and keep the full local copy.
3. Delete and restore scenes, and confirm irrecoverable erasure by naming the scene or version content affected. Link scenes on their outline nodes and offer an entry to write a new scene from a node.
4. Preview the Markdown assembly report and download the file. Add the chosen text's character count to the scene list in a separate backend commit with a query-count test.

## Verification

Test revisions and both archive paths with two windows, including randomized recovery sequences, failed and lost responses, reload, session expiry, long and oversized text, and Chinese composition. Exercise all draft-dependent actions, deletion, restoration, erasure, outline links and the four export report cases. Check real browser behavior and capture the main states in both languages.

The scene plan can save notes up to 30,000 characters, as specified in section 7. The separate 4,000-character cap in section 4 applies to notes used for model preview and generation. The plan editor retains the storage limit and the API is unchanged.

## Follow-ups

F-S2 owns model runs, comparison, paragraph picking and cost.
