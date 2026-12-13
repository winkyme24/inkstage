# Task 081 — Keep the newest confirmed record

> 中文摘要：保存后保留已确认的最新内容，即使较早的读取随后才返回。后台刷新失败时保留编辑器，重新打开时也从最新的缓存开始。首次设置选择服务后，迟到的模型建议只补入尚未填写的字段。

**Review:** Coordinator review.

## Scope

- Keep confirmed records and their query cache from going back to an older revision. For unversioned records, compare a read's start with the last confirmed save in this browser's query client. A read already in flight at confirmation cannot replace that save.
- Check outline, cards, project settings and ideas for failed refreshes and stale cache when reopening. The scene editor is covered by its own task.
- Apply late model suggestions in setup while preserving names the author has edited.
- Test reordered reads and saves, failed refreshes, reopening and late suggestions. Run the outline and cards smoke cases.
