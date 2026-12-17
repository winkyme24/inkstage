# Task 108 — Remove roles and account management

> 中文摘要：从核心移除角色、权限策略、账号管理命令和旧邮箱登录。核心不再读取旧账号列；保留单一身份接口、隔离底座、会话与追加式审计。

**Design:** P3 of [Personal edition](../design/personal-edition.md), sections 3.2 and 8, and [Extension points](../design/extension-points.md), sections 2 and 10.

**Review:** Architect final review (roles, audit).

## Scope

- Delete `app/core/permissions.py`, `config/policy.yaml` and its loading and validation, the tier rules, and every use of them.
- Remove the account CLI commands `create-admin`, `create-user`, `set-role`, `disable-user`, `enable-user` and `audit list`. `reset-password` stays, for the owner.
- Remove the core's email sign-in and its screens and routes. Keep `LocalOwner`, `Extension.identity()` and `app.core.identity` working unchanged.
- Stop reading the legacy account columns (`users.email`, `role`, `status`, `created_by_id`, and password fields where the design removes them from core reading). Make them nullable in a migration on SQLite and PostgreSQL without dropping existing data.
- `prepare_owner` adopts an existing owner only by the installation id and creates one only in an empty database.
- Keep `sessions.key_hash`, the password hasher and the login throttle for identity services and extensions.
- Task 105 follow-ups: `create_session` and `set_user_enabled` acquire the user lock themselves (or assert the caller holds it) so a disabled user's session cannot come back; `core_login_session_id` must not be skipped silently when unset; `create_user` validates the locale.
- Update `AGENTS.md` rules 4 and 5 (and rule 11's note on `policy.yaml`) to their final factual wording about the core's code.

## Tests

- The isolation suite and the append-only tests pass unchanged.
- Removed CLI commands answer as unknown commands and removed routes answer as 404/405.
- The core's remaining audit entries (start password set, changed or removed, password reset from the launcher, and enabling listening beyond loopback) are written in the same transaction as their action.
- A source test verifies that nothing under `server/app` or `web/src` mentions a role (`role`, `operator`, `super_admin`, `policy.yaml`).
- Migrations upgrade an old database with accounts on SQLite and PostgreSQL, and the owner can still open it.
- The extension test suite with an installed identity still passes.

## Acceptance

Nothing in the repository's code mentions a role. The core has no role, policy or multi-account management code, while `LocalOwner`, extension identities, data isolation and append-only audit continue to work.
