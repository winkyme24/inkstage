# Task 023 — Serve the web app and expose bootstrap metadata

> 中文摘要：后端直接提供前端构建产物，支持页面刷新和深链接，并为静态响应设置缓存策略和安全响应头。新增公开的启动元数据接口。配置一个公开地址即可派生写请求允许的来源和会话 Cookie 的 Secure 属性，显式配置仍然优先。

**Prerequisite:** Read sections 7 (G1 and G2), 9.5 and 13 (B3) of `docs/design/frontend.md`. No migration or new dependency.

**Review:** Coordinator review, then architect final review (exposure).

## Scope

1. Mount the built web app from `INKSTAGE_WEB_DIR` after the API and documentation routes. Serve files and fall back to `index.html` for client-side routes. Add the specified security headers, cache fingerprinted assets long-term and prevent caching the index. Preserve the JSON 404 envelope under `/api`, keep `/docs` working and allow startup without a web build.
2. Add public `GET /api/meta` with exactly `version`, `setup_required`, `public_url`, `supported_locales` and `default_locale`. Count accounts of all roles and statuses. Keep the route accessible during a forced password change and register it in the route-completeness suite.
3. Add `INKSTAGE_PUBLIC_URL`. Derive the exact write origin and the cookie Secure flag when the corresponding explicit settings are absent. Document the settings in the server README and environment example.

## Tests required

- Cover files, history fallback, missing builds, traversal, response headers, API 404s and documentation.
- Check the public metadata with zero accounts, a user, an admin and a disabled account. Check the forced-password-change session.
- Verify HTTP and HTTPS derivation, explicit overrides and rejection of an origin mismatch.

## Acceptance criteria

Commit this task file first. Run Ruff lint and format checks, mypy and tests before opening the PR. CI passes on SQLite and PostgreSQL.

## Out of scope

Setup endpoint, launcher, frontend changes and backlog edits.
