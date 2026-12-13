# Task 052 — Project settings and rules

> 中文摘要：用双栏页面编辑项目名称、写作语言、主题、类型、标签、目标形式和严谨程度，并添加、编辑、删除和恢复作者规则。输入保存在本机草稿中；保存前如发现另一窗口已修改同一份内容，用共用对话框请作者选择。接口没有版本条件，几乎同时保存时仍可能由后一次覆盖前一次。

**Prerequisites:** F14 and sections 4.4, 5, 6, 11 and 12 of the [frontend design](../design/frontend.md), the [visual specification](../design/visual.md) and [supplement](../design/visual-screens.md), the shared outline draft store, and the rule trash and restore API.

**Review:** Coordinator review.

## Screen contract

- Register one route `/p/:project/settings/:rule?` for the project settings and selected rule. The project navigation entry is `settings`, order 40, linking to `/p/:project/settings` with label `project-settings:title`. The locale namespace is `project-settings`.
- Use the shared project page, labelled fields, growing textarea, tags, dialog, confirmation, conflict comparison, pagination, notices and regional states. Follow the two-column settings and rules layout with quiet row actions.
- Own keys in `src/features/project-settings/keys.ts`. Read settings through `keys.projectData(id, "project", "settings")`, rules through `keys.projectData(id, "rules", "list", offset)` and `keys.projectData(id, "rules", "detail", ruleId)`, and deleted rules through `keys.projectData(id, "trash", "rules", offset)`. Focused rule reads can scan pages until the rule is found because the API has no rule detail endpoint. Refresh project identity and the project list after a name or language change.

## Scope

1. Edit the project identity and combine changed settings with a fresh server document before saving. Genre choices require an explicit Add. Explain invalid values at the field, including a missing name for Other. Explain what the tools do with each setting and rule scope in the author's language.
2. Show rules in the order returned by the server, newest first. Add, edit, delete, and restore rules with an optional check scope. Keep Recently Deleted separate from active rules. The rule API has no author-defined reorder operation.
3. Store settings and rule drafts from the first keystroke and support opening drafts from other windows. On save, compare only edited fields with a fresh server snapshot and preserve typing that arrives during the save. Show detected differences in the shared comparison dialog, with the draft retained until the author chooses. Explain that settings and rules have no server-side revision check and that simultaneous saves from separate browsers can still overwrite each other. Browser tabs share a write lock where Web Locks are available. Keep form and dialog failures in place.

## Tests and acceptance

- Cover loaded, loading, empty, failed load and failed save states, full settings payloads, draft recovery and comparison, add and edit, rule order, delete and restore, IME and accessibility.
- Run frozen install, lint, type checks, tests, build and browser smoke on Windows. Exercise the real server with temporary data, both locales, both reference sizes, mouse and keyboard. Compare screenshots of the main states with the approved design.

## Out of scope

Revision or reorder endpoints, other trash views, and backlog edits.
