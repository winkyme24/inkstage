# Task 046 — Idea pool and quick capture

> 中文摘要：在项目中搜索和筛选点子，查看标签及其数量，编辑、舍弃、找回或删除点子，并从最近删除中恢复。项目各页的顶栏可快速记录点子，保存失败保留原文，中文组字时回车不提交。转成未安放节点时，先建节点，再按作者的选择处理原点子；第二步失败时说明已建节点，重试只处理原点子。

**Prerequisites:** [Task 036](036-web-patterns.md), the idea trash and restore API, and a shared project-header action slot. Read F13, section 4.3, and sections 5, 6, 11 and 12 of the [frontend design](../design/frontend.md), the [visual guide](../design/visual.md) and its [supplement](../design/visual-screens.md).

**Review:** Coordinator review.

## Scope

1. Register one route, `/p/:project/ideas/:idea?`, for the idea list and selected idea. Register the project navigation entry at order 30, after Cards and before Project Settings. Link to `/p/:project/ideas` and use `ideas:title` for the label. Use the `ideas` locale namespace in English and Simplified Chinese.
2. Use the shared project page, collection and pagination, search, field, tag input, dialog, confirmation, loading, empty, error and notice patterns. Show quick capture at the top of the list and in a dialog opened from the project header. Retain drafts on failure, show action errors inside the dialog, and leave Enter to the input method during composition.
3. Search and page the idea list by status, tag and text. Show tag counts and existing verification notes. Allow editing, discarding, bringing back and deleting ideas. Show a paged Recently Deleted view with restoration. This task brings forward the idea-only trash view described for F16 in the design.
4. Convert an idea to an unplaced outline node after confirming its title, body and what should happen to the idea. If the node is created and the idea update fails, report both outcomes and allow a retry of only the idea update. Do not automatically replay an uncertain write.
5. Define query keys in `features/ideas/keys.ts`: `ideasKey.list(projectId, filters, offset)` under `keys.projectData(projectId, "ideas", "list", ...)`, `ideasKey.detail(projectId, ideaId)` under `"ideas", "detail"`, `ideasKey.tags(projectId)` under `"ideas", "tags"`, and `ideasKey.trash(projectId, offset)` under `"trash", "ideas"`. Invalidate the relevant idea and trash keys after a change. Conversion invalidates the project’s `"outline"` and `"ideas"` resource keys.
6. Use the shared draft store for capture, edits, and conversion progress. Fetch idea detail on each opening and save only changed fields, including any pending tag. Idea writes have no server revision, so concurrent changes to the same field can still overwrite each other.
7. Follow the shared full-height project layout, quiet actions, and inline save receipt. Keep the sidebar available in Recently Deleted and keep earlier results visible while a new search loads.

## Tests required

- Exercise loading, empty, loaded, load failure and retry, save failure with retained text, and keyboard and accessibility behavior.
- Cover project-wide capture, Chinese composition, edit and status transitions, deletion and restoration, and a successful node creation followed by a failed idea update, including a retry that does not create another node.
- Reopen a saved edit and save again, close and recover a pending tag, keep a capture draft across views and reloads, surface a late save failure, and reject a second click if another idea moves under the pointer.

## Follow-ups

- Status totals need an API count beyond the current page. Tag counts cover both statuses.
- Render verification records as readable fields once their supported shapes are defined.
- Carry keyboard focus to the next available action when a row is removed, and restore filter selection and sidebar scroll across project navigation.
- Run frozen install, lint, type checks, tests, build and smoke on Windows. Use the real app and server with temporary data at 1366 × 768 and 1920 × 1080, in both locales and using mouse and keyboard. Keep screenshots outside the repository.

## Out of scope

Online verification, other resource trash views, new shared components, backend changes and the backlog.
