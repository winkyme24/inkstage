# Task 027 — Web shell core (F2a)

> 中文摘要：建立前端外壳，接入会话、登录和首次登录时的强制改密，统一处理接口错误，并为后续页面提供导航、功能登记、加载、空白和错误状态。用真实的 SQLite 服务验证登录和退出。

**Prerequisites:** F1 for the shell, G1 and G2 for the real-server smoke test. Follow [the frontend design](../design/frontend.md), sections 3.1, 6.1–6.6, 6.9, 10 (the two frontend seams), 11, 12 and F2a in section 13.

**Review:** Coordinator review, then architect final review of the shell.

## Scope

1. Add one OpenAPI client and error handler, with cookie credentials and interface-language headers.
2. Bootstrap the session with metadata and the current account. Guard routes, remember the requested path across sign-in, and handle forced password change and origin mismatch centrally.
3. Add sign-in, password change, sign-out and the app frame. Build navigation from the core registry and expose the request-free features hook. Use Radix Primitives for unstyled controls that require an accessible interaction pattern.
4. Add shared loading, empty and error components, with neutral tokens and English and Simplified Chinese strings.
5. Add the SQLite real-server Playwright sign-in/sign-out smoke test and its CI job when G1 and G2 are integrated.
6. Define neutral roles for typography, colour, spacing, sizing, borders, focus and motion in `tokens.css` before applying them. Keep document defaults in `base.css` and component styles in colocated CSS Modules. Use relative imports so the existing feature boundary applies.
7. Supply i18next through `I18nextProvider` and apply account locale changes with `changeLanguage`. Declare the runtime error translation families as typed lists for locale coverage.
8. Keep both navigation regions in the header, with a slot for the current project title. Reserve neutral token roles for the outline columns and folding thresholds, state marks, form results and notices.
9. For a 404 from a same-origin app asset, show a plain upgrade notice and a reload button. Leave the page mounted and let draft editors veto reload until unsaved text is safe.
10. Keep the built app compatible with the server's CSP. Use external same-origin files for scripts and styles, with no inline scripts, inline styles, `data:` images or external requests.

## Tests required

- Exercise startup and mid-session 401s, forced password change while metadata stays available, origin mismatch, envelope and fallback errors, field validation, and ungated core navigation.
- Check accessibility for each screen's main states, keyboard form input including composition, and locale coverage.
- Use jsdom for component tests. Check that component styles contain no literal colours, fonts or pixels outside `styles/`.
- Run the Playwright smoke test against the built app served by FastAPI with SQLite.
- Check that an asset 404 shows the notice and preserves the open form. Fail Playwright on CSP violations reported in the browser console.

## Acceptance criteria

Install from the committed lockfile and run lint, type checks, tests and build from a clean Windows checkout. Run the smoke test when serving and metadata are integrated. All CI checks pass once the PR is open.

## Out of scope

Account and project list screens, setup forms, keys, the draft store, backend extension loading and the visual skin.
