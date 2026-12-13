# Inkstage web

Use Node.js 22.13 or later in the 22 series, or Node.js 24 or later, and pnpm 10.
Run these commands from `web/`.

```sh
pnpm install --frozen-lockfile
pnpm lint
pnpm type-check
pnpm test
pnpm build
```

Vite writes the build to `dist/`. Run the built shell through FastAPI with
web serving enabled so cookies, history routing and the relative API share an
origin. Develop screens against the built app. `pnpm dev` starts Vite for
frontend tooling without an API proxy. The shell requires the server's
`GET /api/meta` endpoint. Component
tests use MSW and run independently of a local server.

`pnpm test` expects the full suite and fails if a test file is missing or
unfinished. For a focused run, use `pnpm exec vitest run tests/api.test.ts`.

## Adding a screen

1. Files: one folder `src/features/<name>/`; one `<name>.route.tsx` that registers the route and the navigation entry; one locale file per language, named after the feature; tests in `web/tests/<name>.test.tsx`. No edit to `shell/`, `api/`, `styles/`, `shared/` or another feature. If something shared is missing, stop and say so in the PR.
2. Calls only through `useApi()`. A failed call throws `ApiError`; never read `.error` from the result. Choose behaviour by `code`, show `message` unchanged. Do nothing for the session codes (401, forced password change, origin): the shell acts.
3. Errors in place: a failed load shows `ErrorState` with retry in that region; a failed save shows beside the control and the input is kept; field errors through `fieldErrors`. A write answering "outcome unknown" is never repeated automatically: reload the resource, the author decides.
4. Reads through the query cache with keys from `api/keys.ts`. No retry and no polling outside the run poller (F8). After a write, invalidate the keys it touches; never patch another feature's cached data.
5. Money: show the server's strings; no arithmetic, no rounding; "unknown" stays a word. The known amount is a lower bound while calls of unknown cost exist.
6. Forms: copy server data into the form once; a refetch never overwrites typing. Text that matters goes through the draft store once F6 exists; until then the form registers with the reload veto, as the sign-in form does.
7. Text: every string through `t()` with a literal namespaced key in `en` and `zh-CN`; API codes through `common:codes.<Group>.<code>`; no label table in code.
8. Styles: a CSS Module beside the component, values only from existing tokens, media queries only by the named breakpoints. A missing token is requested, not invented. No inline style, no `data:` image.
9. Keyboard and input methods: everything reachable by keyboard; no single-letter shortcut; nothing fires on Enter during composition.
10. Tests: each main state (loading, empty, loaded, load failed, save failed) with scripted answers typed from the schema, plus the automated accessibility check. Invented sample text only.

Register authenticated routes with `registerShellRoute` and navigation with
`registerNavigation`. At desktop widths the shell keeps Outline and Writing in
view and can move other project links into More in their registered order.
Use `registerProjectHeaderAction` from
`shell/navigation.ts` to add an ordered component to the header of loaded
project pages. Register it from the feature's route or a module imported by that
route. The app and locale suite load route modules automatically.
Use `useSignedInUser()` for the account and `useProject()` for the project.
After saving its name, invalidate `keys.project(project.id)` to refresh the
header and `keys.projects` to refresh the list. Use `keys.projectData(id, ...parts)`
for reads within a project and `keys.projectScope(id)` to invalidate them as a
group. Register the list and its
selected-card view under one pattern if they share an editor.

A feature can import another feature's `public.ts`, which names each export intended for reuse.
Import another feature's `keys.ts` only to pass a query key to `invalidateQueries`.

After deleting a project, call `forgetProject(user.id, project.id)` to clear
that account's remembered project. Project headers refresh on invalidation
within the current tab. Reload to see a rename made in another tab.

Use `useNotify().saved()` for a saved notice and `useNotify().adopted(undo)` for
adoption with undo. `useNotify().couldNotSave(error)` owns the failure message
when there is no in-place feedback. The API handler leaves unexpected errors
with the caller so the author sees one message.

For a component stylesheet that uses shared media queries, import
`styles/breakpoints.css` with the appropriate relative path and use
`@media (--breakpoint-details)` or one of the other names declared there.
The build expands these into standard media queries.

## Drafts for editors

Import `getDraftStore` and `registerDraftWriter` from `src/shared/draft-store.ts`.
Follow these rules for every editor.

- **A.** Await `getDraftStore()` before accepting input. Register a writer only
  for an editor that already saves automatically. Sign-out lists manual-save
  drafts and asks whether to keep them for the next sign-in.
- **B.** Pass only fields the author changed to
  `store.write(scope, revision, title, changedFields)`, on every keystroke.
  Use the signed-in account ID, project ID, resource and resource ID in scope.
- **C.** Send the loaded revision on each versioned write. Pass `0` for a
  resource without a revision. A zero revision gives no conflict protection.
- **D.** After a failed save, pause automatic saving and show that pause next
  to Save. A definite server refusal allows another edit to resume it. An
  unknown outcome requires the author to reload the resource and decide when
  to save again.
- **E.** Use `store.save(draft, write)` and allow one save at a time per editor.
  Return the confirmed revision from the callback and registered writer for
  versioned resources. The store clears that exact snapshot and rebases any
  later edits without replacing their text. Existing unversioned callbacks
  can continue to return nothing.
- **F.** Use `store.discard(draft)` only for an explicit author discard, check
  the result, and keep the text visible if storage refuses the removal.
- **G.** Pass prose as one field per document or prose input. Conflict resolution
  saves or discards an entire edited field.
- **H.** Show a local-storage failure if `store.write()` returns `stored: false`.
  Keep accepting changes in memory while the store vetoes reload.
- **I.** Use `DraftDialog` when a dialog edits text. Cancel, Escape and the close
  button ask whether to keep editing or discard unsaved changes. Discard
  removes this dialog's draft. Leaving or reloading the page keeps it for
  recovery, and sign-out lists it for the author to decide.

List candidates with `store.list(accountId, scope)`. Restore drafts from this
tab as unsaved input, using the store's order. Opening another window's draft
means copying its fields through `store.write()` in the current tab. Subscribe
with `store.subscribe(listener, scope)` so an open editor sees a confirmed save
even when sign-out or an earlier editor made the request. A `remote` event
reports only the scope and revision. Reload the resource and call
`store.acknowledge(snapshot, revision)` only when every edited field matches
what the server has now. Do the same after an unknown outcome with an exact
match. A failed or missing read leaves the draft in place.

| Event                                               | What is stored afterwards                                                                      | What the author sees                                                                                                 |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Type or reopen a node                               | One latest draft for the resource in this tab. Older-format copies can still be opened.        | The newest text returns after reopening or reloading.                                                                |
| Copy a draft from another window or duplicate a tab | Each open editor keeps its own copy. Saving or discarding the copy cannot remove the original. | The other editor keeps its text. It can reconcile a confirmed save after checking the server.                        |
| Save succeeds while more text is typed              | The saved snapshot is cleared. New text stays in the current draft at the confirmed revision.  | Saved text is reflected in the editor and newer input stays unsaved.                                                 |
| Save fails or the answer is unknown                 | The latest text stays. A definite refusal allows another edit to resume saving.                | The failure stays visible when moving away. An unknown outcome requires checking the resource before trying again.   |
| Explicit discard                                    | This editor's exact snapshot is removed if storage permits.                                    | The current server text returns. A failed removal leaves the draft visible.                                          |
| Storage refuses a write                             | The latest text remains in memory.                                                             | The editor says it was not saved and vetoes reload while the text only exists in memory.                             |
| Sign out, or return from the sign-out dialog        | This tab tries its registered writers for eligible drafts. Unconfirmed drafts are kept.        | A successful write clears the matching editor immediately. Unstored text prompts the author to keep the window open. |

## Browser smoke tests

With uv and Python 3.12 available, run `uv sync --locked` from `server/` first.
Then run these commands from `web/`.

```sh
pnpm exec playwright install --only-shell chromium
pnpm smoke
```

The smoke command builds and serves the app through FastAPI on loopback. It
uses a temporary SQLite database and a generated test account. The tests cover
sign-in, sign-out and recovery from a missing asset, and fail on browser CSP
violations or off-origin requests.
The server takes a free loopback port, so separate worktrees can run smoke at
the same time.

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

## Approved shared layouts (Task 055)

- `ProjectPage` fills the available shell space. Remove page-level
  compensation for the former main padding. Use `layout="outline"` for the
  narrower tree inset and manage vertical spacing inside the work area.
- Omit `title` on `ProjectPage` or `AccountPage` when its content already
  provides an `h1`. The account frame supplies its own top padding.
- Keep project shortcuts registered through `registerProjectHeaderAction`.
  Use `HeaderAction` for their trigger and include the plus sign in the
  translated idea-capture label. Keep account navigation in the right group.
- Use `Field variant="compact"` with `GrowingTextarea variant="compact"` for
  quick entry. The label stays available to assistive technology. Use
  `variant="ruled"` on both for outline manuscript fields, with `rows={4}` for
  body and `rows={3}` for purpose.
- Set `EditorFrame metadata={{ path, state, pin }}` for an outline editor.
  Pass the current title as `title` for the page heading and render its
  editable control as a compact field with a `variant="title"` textarea.
  Use `StateSelect` and `PinToggle` for the two independent controls.
- Use `QuietAction` and `QuietLink` for row commands, with `destructive` for a
  delete command. Place dialog commands in `actions` and use `PrimaryAction`
  or `PrimaryLink` for the primary command. `ConfirmDialog beforeConfirm`
  inserts a secondary command such as export between Cancel and Confirm.
- Place `SavedReceipt` by the saved field or trigger. `useSavedReceipt()`
  supplies `revision`, `saved()` and `clear()`. Clear local receipts on edit,
  view changes and dialog open. The existing `notify.saved()` shows an inline
  header receipt.
- For project lists choose `SelectionList layout="project"`, optionally
  `density="compact"`. Supply `description`, `time` and `actions` separately.
  For a project landing with no rows, use `EmptyState illustrated standalone`
  and its `afterActions` slot for the aligned recently deleted disclosure.
- Choose `FoldingDetails layout="outline"` for the flush dividing rule and
  manuscript inset. Use `CoverSwitch` and `CardStamp` for the cover control
  and involved-card marks.
- For usage tables choose `DataTable captionStyle="section"`; choose
  `"hidden"` for a detail table with a screen-reader-only caption.
  `rowHeaderWeight="normal"` and `verticalAlign="middle"` preserve table
  semantics. Reserve number columns for values that should never wrap.
- Use `CollapsibleSection emphasis` for a whole-row summary and
  `Notice density="compact"` for consecutive test results.
