# Task 053 — First-run setup

> 中文摘要：首次打开墨台时，引导作者创建账号、添加模型密钥和创建或导入第一个项目。后两步可以跳过，之后仍可以继续。完成项目后直接进入脉络。

**Prerequisites:** B3, B4, F2a, F2b and F4. Follow [frontend design](../design/frontend.md), sections 6, 8, 11 and 12, and the [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Scope

1. Register `/setup` for the account, model key and first-project steps. The dedicated setup header shows progress and has no permanent navigation entry. A signed-in account that still needs setup gets a dismissible offer and a model-key link when appropriate. Use the `setup` locale namespace, the shared account frame, fields and notices, and the keys feature's public form.
2. Take the launcher token from the address fragment and remove it from the address immediately. Keep it in memory for account creation. Explain how to reopen setup when the token is missing, stop submitting if the token has expired, and reload metadata and go to sign-in after a 404.
3. Start a signed-in session from the account creation response. Resume according to the existence of a key or project, and never submit account creation in a resumed flow. Reuse the model-key form with an explicit skip and a separate next step. Create a blank project or import a project bundle and open its outline.
4. Keep setup queries in `keys.ts`. Use `[userId, "credentials", "setup"]` for key presence and `["projects", "setup", userId]` for project presence. The keys feature supplies provider presets and key actions through its public hook. Invalidate the existing credential and project scopes after writes.

## Tests required

- Check missing and expired tokens, fragment removal, the setup 404, failure feedback, language, skipped and resumed steps, project creation and import. Include keyboard and automated accessibility checks.
- Run frozen install, lint, type checks, tests, build and smoke on Windows. In the real browser, start with an empty temporary data folder and proceed through the first outline node. Check English and Simplified Chinese at 1366 × 768 and 1920 × 1080, and compare the captured states with the approved design.

## Out of scope

Launcher and backend setup changes, other account settings, and the backlog.
