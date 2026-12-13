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

Vite prints the URL for the bilingual placeholder page. The build is written to
`dist/`.

After changing a backend API contract, regenerate and commit both files in
`src/api/`. The export uses uv and the backend's locked Python dependencies.

```sh
pnpm export:api
pnpm gen:api
git diff -- src/api/openapi.json src/api/schema.d.ts
```

The locale tests compare every JSON namespace. Use literal, namespace-qualified
keys in calls to `t()`. Codes from OpenAPI string enums and literals are covered
separately under `common:codes`.
