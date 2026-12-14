# Web extension overlays

Copy an overlay into `web/src/extensions/<name>/` in a checkout of the core commit it targets. The folder ignores local files. Only this README belongs in the core repository.

From `web/`, run `pnpm lint`, `pnpm type-check`, `pnpm test --mode extensions` and `pnpm build --mode extensions`. Use `pnpm dev --mode extensions` for local development. The default build and the Windows packaging script use the ordinary Vite mode even when ignored overlay files are present. CI starts from a clean checkout and uses the same default build.

Register routes in `*.route.tsx` under `/me/x/<name>/…` or `/p/:project/x/<name>/…` using the shell registries. If a route or navigation entry names a feature, the shell keeps the first successful lookup for the signed-in session. It retries failed lookups twice with increasing delays, then tries again if the window regains focus or the network reconnects. Navigation entries appear after the server reports their feature, including locked features. Feature state governs new work in the extension, so routes remain available for reading and exporting existing results.

Put messages in `locales/en/` and `locales/zh-CN/` inside the overlay. Use matching keys under `x-<name>.json` or `x-<name>-<suffix>.json`. Import the core API, shell and shared modules directly. Call `createExtensionApi<paths>(api)` with the core API from `useApi()` to reuse its same-origin transport, session handling and locale. Generate `paths` from the live OpenAPI document with the matching extension installed.
