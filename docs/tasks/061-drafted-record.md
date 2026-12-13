# Task 061 — Shared drafted record editor

> 中文摘要：把记录编辑的草稿、保存、版本冲突和恢复流程收进共用钩子，先由脉络编辑器使用。在关掉的窗口留下的草稿仍可恢复，保存副本或明确舍弃时只清理仍是原版本且没有打开窗口持有的草稿。

**Prerequisites:** Task 043, including save on leaving an outline field or editor.

**Review:** Coordinator review, then architect final review.

## Scope

- Share draft decisions and save state through `useDraftedRecord`. Preserve the outline's existing UI and shortcuts. Other editors adopt the hook in their own tasks.
- Support automatic and explicit save, confirmed revisions, exact reconciliation, rejected and unknown outcomes, safe discard, and local storage failure. A revision of zero supports unversioned records. Empty new rows are valid drafts. Explicit-save dialogs ask before abandoning changes. Prose is a single field and the caller can implement conflict writes that preserve the losing side on the server.
- Distinguish drafts of this tab, open peers and closed editors. A confirmed save of a recovered copy can remove an unchanged closed source. Explicit removal requires confirmation and the same ownership and version checks.
- Document the interface in the web README. Move randomized editor sequences to the hook and retain storage invariants and outline regression coverage.
