# Task 105 — Core services for an extension identity

扩展身份通过核心服务创建用户、管理会话，并在同一事务中记录账号操作。隔离测试使用已安装的示例身份验证：即使账号拥有扩展定义的管理权限，也无法读取其他作者的内容。

Review order is coordinator review, then architect final review.

## Scope

- Add one role-neutral service module for creating and locking users, enabling or disabling them, creating sessions, and revoking one or all sessions. Callers own the write transaction and acquire the user lock before changes that must serialize. Disabling revokes every session in that transaction. The temporary legacy values must exclude service-created accounts from shipped sign-in and local owner adoption. Reuse the session services in the local identity.
- Register namespaced audit actions at extension load. Record account actions with an actor UUID and allow only UUIDs and known field names in details. Provide a paged audit metadata reader for callers that apply their own authorization.
- Let the isolation contribution name ownerless account infrastructure tables with reasons and supply account creation and sign-in for the installed identity. Keep the default test identity when there is no contribution. Run the full isolation suite with an installed sample, including cross-owner checks for an account with management rights, on SQLite and PostgreSQL.
- Make tests that require a particular identity select it explicitly. Describe the service and test contracts in the extension design.

P3 owns removal of legacy account features. Routes and screens are outside this task.

## Identity choices in the test suite

- The isolation fixtures choose the installed identity when it provides an account fixture. Locale assertions in the assist, bundle, scene API, scene budget and SQLite lock tests set the account locale through test setup. Concurrent sign-in uses the selected identity's sign-in callback.
- Assist and manuscript migration tests sign in again after crossing the revision that adds the session key hash, so they can verify migrated application data with the selected identity.
- Route coverage selects the personal routes, the fallback test sign-in, or the installed extension's declared routes according to the identity in use.
- Legacy account tests explicitly select the legacy email identity. Personal owner tests and launcher subprocess tests explicitly select the personal identity. The interactive trial test supplies its own launcher handoff response.
