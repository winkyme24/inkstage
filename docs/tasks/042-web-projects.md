# Task 042 — Account and project list (F2b)

> 中文摘要：在项目列表中新建、重命名、删除、恢复和导入项目，并在账号页保存界面语言或前往修改密码。项目包始终导入为新项目，导入结果列出未能保留的引用。

**Prerequisites:** Tasks 027, 031, 035, 036 and 037. Follow the [frontend design](../design/frontend.md) and [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Routes and navigation

| Registered pattern | Navigation area | Order | Label key |
| --- | --- | ---: | --- |
| `/projects` | account | 10 | `projects:title` |
| `/me/account` | account | 40 | `projects:account.title` |

Both routes belong to `features/projects` and use the `projects` locale namespace. Project actions open dialogs on the list. The account page links to the shell's existing `/password` form.

## Scope

1. Replace the shell's project placeholder. Show project names, writing languages and update times in pages of ten. Create a project with a name and writing language and open its outline. Rename only the name. Confirm deletion, offer export first, clear the remembered project on success and explain how to restore it from the recently deleted list.
2. Import a project file with an optional name. Show server errors in the import dialog, including an oversized file, unsupported version and invalid content. On success show import counts and dropped references, with a choice to open the new project or return to the list.
3. Show the account display name and interface language. Persist the selected locale with `PATCH /api/me` before switching i18next. Use the shell's password form and sign-out action.
4. Reuse AccountPage, SelectionList, Pagination, EmptyState, ErrorState, Dialog, ConfirmDialog, FormSection and Field. Use existing design tokens and register unsaved input with the reload veto.
5. Keep keys in `features/projects/keys.ts`. Use `keys.account` for the account and `[...keys.projects, "active", page]` and `[...keys.projects, "trash", page]` for the lists. Invalidate `keys.projects` after create, rename, delete, import and restore. Also invalidate `keys.project(id)` after rename.

## Tests required

- Exercise loading, empty, populated, paging and load failure. Cover create, rename, delete, restore and import, including in-place failures, preserved input and dropped references.
- Verify the language changes after a successful save, stays on its prior setting after failure, and the password link reaches the existing form. Check the accessible names, focus behavior and automated accessibility violations.

## Acceptance criteria

Run the frozen install, lint, type checks, tests, build and smoke on Windows. Use both languages and both mouse and keyboard against the real server at 1366 × 768 and 1920 × 1080. Capture the main states outside the repository and confirm CI passes.

## Out of scope

Project settings, export and transfer screens, changes to the shell beyond removing the project placeholder, and trash views for resources inside a project.
