# Task 098 — Open without sign-in

> 中文摘要：双击快捷方式就能打开墨台。首次启动选择界面语言，可以添加模型密钥，然后创建第一个项目。旧数据库保留原有数据，管理员的密码成为启动密码。

**Design:** Second half of P2 of [Personal edition](../design/personal-edition.md), sections 2, 3 and 8.

**Review:** Coordinator review, then architect final review.

## Goal

Open the personal edition from its shortcut and resume writing without an account.

## Scope

- Create or adopt one owner transactionally. Exchange a short-lived launcher token for an installation-specific cookie and a separate session key.
- Keep browser request protections in place, refuse WebSockets and require tickets for browser downloads.
- Offer a start password and allow only password-protected network listening. Preserve pending password changes and audit changes to access.
- Replace email sign-in with first run, local password and shortcut screens. Update the Windows package, smoke tests, trial helper and user documentation.

## Tests

- Cover the threats in section 2.2, token expiry and replay, session and ticket binding, independent installations, and password throttling and recovery.
- Exercise empty and existing databases on SQLite and PostgreSQL, including multiple accounts and a pending password change.
- Enforce read-only safe methods at runtime, retain the full isolation suite with a test identity, and exercise Uvicorn access logging.
- Open the packaged app through the launcher and complete first run without signing in.

## Acceptance

A new author can double-click the shortcut and start writing. Returning authors reach their work without entering an email or password unless a start password is set.

## Out of scope

Removing the legacy account implementation, roles and policy, the web-edition page and the migration baseline.
