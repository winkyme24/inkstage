# Task 074 — Import a finished manuscript in the web workbench

> 中文摘要：从正文列表导入已写好的章节。先核对解码文字、分章与未进入正文的内容，再确认位置与字数差额。导入后逐场显示结果，并可移除未改动的场。

**Design:** F-T2 in [Text outputs](../design/text-outputs.md), sections 6, 10, 11 and 12. Requires Task 066 and the writing workbench.

**Review:** coordinator review, then a second review for loss of text.

## Scope

1. Open the import from the empty scene list or its menu. Use the existing scene route and navigation entry.
2. Show decoded text and encoding, then proposed chapters with their original location, length, first line and any doubtful split. Preserve the file and choices when going back.
3. Show and download the report with the three source character totals. Refresh it after edits and require explicit acceptance of the current difference if the totals disagree.
4. Show the planned scenes, their source positions and continuation parts before confirming with the same file and options. Preserve choices when the answer is lost or the preview is stale. Let the author recover the matching confirmation explicitly and show what was created. Show earlier project imports with their dates, chapter counts and remaining scene counts before a new confirmation, and offer to remove an earlier import.
5. Test the steps with typed API fixtures and run browser smoke in both languages with invented text.

## Frontend contract

- Route and navigation: reuse the scene workbench entry. No output route or navigation entry in this task.
- Locale namespace: `manuscript-import`.
- Shared patterns: project page, field and action controls, notices, loading and error states, confirmation dialog.
- Keys: scene reads and invalidation use the workbench's scene keys. The preview belongs to the selected browser file and its current choices.

## Tab recovery

The tab keeps the import choices and the ID of a confirmation awaiting a result, scoped to the signed-in account, project and file digest. Reopening asks the author to reselect the file. Recovery uses the token from a matching fresh preview. The file bytes, decoded sample, report and token stay out of browser storage. A storage failure leaves the current choices available in the open wizard and is shown beside the preview.

## Out of scope

The book and screenplay screens, exporting books, and changes to the reader.
