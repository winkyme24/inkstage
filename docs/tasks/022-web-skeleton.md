# Task 022 — Web skeleton (F1)

> 中文摘要：建立前端开发和持续集成的基础。用一个双语占位页验证构建，检查翻译键和接口类型是否同步，为后续页面开发做准备。

**Prerequisite:** None. Follow [the frontend design](../design/frontend.md), sections 6.1, 6.2, 6.4, 6.6, 12 and F1 in section 13.

**Review:** Coordinator review, then architect final review. This is the first PR of the frontend layer.

## Scope

1. Add `web/` with Vite, React, strict TypeScript, ESLint, Prettier, Vitest and a committed pnpm lockfile. Enforce the feature import boundary, including the shared outline and assist boundary.
2. Initialize i18next with English and Simplified Chinese, match the document language to the interface language, and render a single translated placeholder. Add neutral CSS design tokens.
3. Commit the backend OpenAPI export and generated TypeScript types. Check both for drift in CI and keep interim response types in `api/untyped.ts` until G5a.
4. Add a web CI job alongside the existing backend jobs and a short developer README with commands.

## Tests required

- Check matching locale namespaces and keys, unused and missing keys, and translations for API codes.
- Exercise the allowed and forbidden feature imports and browser language selection.
- Verify API generation reproduces the committed files.

## Acceptance criteria

Install from the committed lockfile and run lint, type check, tests and build from a clean Windows checkout. All web and backend CI checks pass.

## Out of scope

Sign-in, routing, API client behavior, feature screens, the visual design and Playwright smoke tests. Backend response models belong to G5a.
