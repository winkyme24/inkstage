# Inkstage web

Use Node.js 22.13 or later in the 22 series, or Node.js 24 or later, and pnpm 10.
Run these commands from `web/`.

```sh
pnpm install --frozen-lockfile
pnpm dev
pnpm lint
pnpm type-check
pnpm test
pnpm build
```

Vite writes the build to `dist/`. Run the built shell through FastAPI with
web serving enabled so cookies, history routing and the relative API share an
origin. The shell requires the server's `GET /api/meta` endpoint. Component
tests use MSW and run independently of a local server.

`pnpm test` expects the full suite and fails if a test file is missing or
unfinished. For a focused run, use `pnpm exec vitest run tests/api.test.ts`.

Register new authenticated screens with `registerShellRoute` in a
`src/features/**/*.route.tsx` module. The app loads those modules automatically.

For a component stylesheet that uses shared media queries, import
`styles/breakpoints.css` with the appropriate relative path and use
`@media (--breakpoint-details)` or one of the other names declared there.
The build expands these into standard media queries.

## Browser smoke tests

With uv and Python 3.12 available, run these commands from `web/`.

```sh
pnpm exec playwright install --only-shell chromium
pnpm smoke
```

The smoke command builds and serves the app through FastAPI on loopback. It
uses a temporary SQLite database and a generated test account. The tests cover
sign-in, sign-out and recovery from a missing asset, and fail on browser CSP
violations or off-origin requests.

## After changing the backend API

Use the same Node.js and pnpm versions as above and have uv available. Run these
commands from `web/` for any change to the OpenAPI contract. The exporter uses
the backend's locked Python dependencies without starting the server.

```sh
pnpm install --frozen-lockfile
pnpm export:api
pnpm gen:api
git diff -- src/api/openapi.json src/api/schema.d.ts
pnpm test
```

Commit both generated files with the API change. If the locale test reports a
new or removed enum value, update the group named in the failure in both
`src/locales/en/common.json` and `src/locales/zh-CN/common.json`. For example,
outline and assist each have their own label for `fixed` under
`common:codes.State.fixed` and `common:codes.ItemState.fixed`.

## Translation keys

Use literal, namespace-qualified keys in calls to `t()`. A template with a
fixed API code group can interpolate one code because the test checks all
published labels for the group. For plurals, use the base key with i18next's
`count` option and supply the language's plural forms. English uses `_one` and
`_other`, and Simplified Chinese uses `_other`.
