# Task 091 — Extension loader and backend surface

> 中文摘要：启动时发现并校验由服务器运营者安装的扩展，挂载各自的 API 并合并错误消息。登录后可查询扩展及其功能状态。核心写作功能照常运行，网页端导出的 API 契约保持原样。

**Design:** E1 of [Extension points](../design/extension-points.md), sections 1, 2, 5, 7, 10, 13 and 14.

**Review:** Coordinator review, then architect final review.

## Goal

Provide the backend interface for operator-installed extensions with a working standalone core.

## Scope

- Define the version 1 protocol, core services, and feature states. Discover packages through `inkstage.extensions` at startup.
- Validate names, versions, routes, and bilingual error messages. Register routes beneath `/api/x/{name}/` with the core request checks. Refuse startup when validation or initialization fails, including when an extension requires database support.
- Initialize extensions after core recovery. Expose signed-in discovery and feature-state endpoints and the standard bilingual `feature.locked` error helper.
- Add a sample under the server tests with one route and one feature.

## Tests

- Check empty responses and the existing route list without extensions. Exercise discovery, routing, sign-in, origin and forced password change with the sample.
- Reject incompatible API versions, duplicate names, invalid paths, unsupported database declarations and invalid message sets. Check cleanup on startup failure.
- Check bilingual error envelopes and isolate failures in feature lookups. Verify that existing core routes have no feature-state dependency.

## Acceptance

- The core CI passes with no installed extensions and no skipped tests.
- The exported web API contract is unchanged. The live schema exposes the extension surface for clients that need its types.

## Out of scope

Extension tables, migrations, project lifecycle integration, test registry contributions, frontend integration, payers and output modules.
