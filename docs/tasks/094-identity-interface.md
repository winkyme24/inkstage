# Task 094 — The identity interface

> 中文摘要：为当前用户查询增加统一接口，默认仍用现有的邮箱登录。扩展可提供自己的身份实现，接管登录路由、请求检查和会话处理。本次保留现有登录、首次设置、改密、命令行和启动器行为，并处理扩展数据评审留下的五项问题。

**Design:** P1 of [Personal edition](../design/personal-edition.md), sections 2, 3 and 8, and [Extension points](../design/extension-points.md), sections 2, 7, 10 and 13.

**Review:** Coordinator review, then architect final review.

## Goal

Resolve the current user once per request through the selected identity, preserving the signed-in user's error language and the existing short read transaction.

## Scope

- Add the identity protocol and wrap the existing email sign-in, request checks, routes and session handling. Mount the selected identity's routes.
- Allow at most one extension to supply an identity. Raise the extension API to 2 and update the sample extension and contract documentation.
- Reject extension names with overlapping table prefixes. Document the project-first lock order for `interrupt_project` and the FastAPI route validation to check when upgrading.
- Preserve the launcher's PostgreSQL connection error and test the shared SQLite migration helper's foreign-key failure branch.

## Tests

- Run the existing suite on SQLite and PostgreSQL. Check that the sample identity reaches core routes, that the default sign-in routes are absent with it, and that two identity providers stop startup.
- Add a source test for reads of account role, status and email outside the identity package, with a reason for each temporary exception that P3 will remove.
- Cover rejected overlapping names, a foreign-key violation detected by the batch helper and an unreachable PostgreSQL database in the launcher.

## Acceptance

- Email sign-in, setup, password changes, the CLI and the launcher retain their existing behavior.
- Extension routes remain subject to the selected identity's request checks and require a current user.

## Out of scope

Opening without sign-in (P2) and removing roles and account management (P3).
