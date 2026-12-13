# Task 047 — Web import and export (F15)

> 中文摘要：在项目的导入导出页下载 Markdown 或项目包，可选择整个项目、一个节点及其下级或多张卡片。页面提示项目包能否重新导入，并指引作者从项目列表导入项目包、从脉络页导入已有大纲。

**Prerequisites:** The shared web foundations and screen patterns (Tasks 037 and 036). Follow [frontend design](../design/frontend.md), sections 4.7, 5, 6, 11, 12 and F15 in section 13, and the [visual specifications](../design/visual.md) and [supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Scope

1. Register `/p/:project/transfer` and the project navigation entry in fifth position (order 50, label `transfer:title`). Use the `transfer` namespace in English and Simplified Chinese.
2. Use the shared project page frame, form sections, search, pagination, region states, and inline notices. Use the shared search field and selection list for outline nodes, with indented titles in tree order. Reuse Task 040's searchable card picker. Keep export choices and import directions side by side on desktop and stacked in reading order on narrow windows.
3. Choose Markdown or a project bundle and select the whole project, an outline node with descendants, or one or more cards. Offer card revision history for bundles. Explain why download is unavailable without the required selection and state that exports exclude keys, usage, and adoption records.
4. Let the browser download from the export GET address. Use the server's `Inkstage-Import-Exceeds` result for the import warning. A separate header check, if needed, must not read the download body into memory. Escalate if the current API cannot provide the warning.
5. Link project-bundle import to the project list and pasted outline import to the outline. Bundle import creates a new project. Make a named copy in one action if it can use the existing endpoints safely. Otherwise show the export and import steps and record the combined action under Follow-ups.
6. Define query keys in `transfer/keys.ts`. Use `keys.projectData(id, "outline", "transfer")` for the outline and `keys.projectData(id, "cards", "transfer", kind, query, offset)` for card search pages. A successful copy invalidates `keys.projects`.

## Tests required

- Cover format, scope, history, loading, empty selections, read failures and retry, an oversized bundle warning, browser download parameters, import destinations, and accessibility using typed responses.
- If a combined copy is implemented, cover its name, result, oversized bundle, failed import, and absence of automatic retries for an unknown write outcome.
- Run frozen install, lint, type check, tests, build and smoke on Windows. Check the real server with temporary data in both locales at 1366 × 768 and 1920 × 1080 by mouse and keyboard. Capture the main states outside the repository.

## Acceptance criteria

Open the PR against `main` after Task 036 merges. CI passes. Follow the web screen rules and record any remaining work in the PR.

## Out of scope

Backend changes, new shared components, the project list import form, and outline-text import itself.
