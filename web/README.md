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

Use `useDraftedRecord` from `src/shared/useDraftedRecord.ts` for a record editor.
Await `getDraftStore()` and load the record before mounting the editor. Key the
editor by the resource ID so changing records closes the previous editor.
Use a stable scope that includes the account, project, resource and record IDs.

- Supply the current `record`, a `fields` projection, the `revision` accessor,
  a `title` for draft listings, and a pure `merge` for applying a confirmed
  snapshot received from another editor. Supply `load` for a fresh read and
  `write(draft, current?)` to send just the changed fields and the loaded
  revision or the confirmed conflict revision. Return the confirmed record.
  Use `onSaved` to invalidate the resource and its list. Map validation errors
  through `errorFields` and display them beside the corresponding controls.
- Bind inputs to `values` and call `update` on each change. Spread `fieldEvents`
  on the fields container for focus and composition handling. Point
  `discardButton` at the discard control and bind its blur to
  `resumeAfterDiscardFocus`. Pass fields that should save immediately via
  `immediate`. The hook handles the pause timer and editor close.
- Use `stage({})` to persist a deliberately added empty row under a stable
  local ID before it has any values. Include that row among the drafts when
  reconstructing a list. Use `stage(changes)` for edits involving several
  fields at once. One prose document is one field, including long documents.
- For an explicit-save dialog pass `automatic: false`. Call `save()` on Save
  and close after it returns true. Route Escape, Cancel and outside dismissal
  through `cancel.request()`. Use `cancel.open`, `cancel.close()` and
  `cancel.discard()` with `ConfirmDraftDiscard` to ask before discarding. A pending write cannot
  be discarded. Explicit-save drafts also skip the sign-out flush.
- For automatically saved records, register a writer in the route module so
  sign-out can save eligible drafts after an editor has closed. Writers
  return the confirmed revision. Versioned is the default, including for a
  scene draft that starts at revision zero. Pass `versioned: false` and
  a zero revision accessor for settings, ideas and rules. A versioned retry
  uses the same revision after a fresh read verifies it. An unknown unversioned outcome cannot be retried unless
  `reviewUnknown` confirms what happened or establishes that retry is safe.
- Before a server action that depends on saved text, await `flushDraft()`.
  It waits for an active save and saves newer edits if needed. Continue only
  on `{ status: "confirmed", record }` and use that record. An unsaved result
  reports whether the editor is blocked, conflicted, deleted, failed or
  still has an unknown write outcome. Autosave resumes after dialogs close.
  For a caller-controlled suspension, pass `suspended` and clear it to resume.
- Render `status`, `errors` and `stored`. If local storage refuses a write,
  keep the editor usable and show that the text is only in memory. Show
  `conflict.current` in the shared dialog when `conflict.open`. Connect its
  close action to `conflict.close()` and its keep-mine action to
  `conflict.resolve()`. Ordinary records can keep the server version with
  `discard(conflict.current)`. In prose, both keep-mine and keep-the-other
  must call `conflict.resolve(writeResolution)` to archive the losing side
  on the server and return the confirmed winner. A callback failure keeps
  the local draft.
- Spread `recovery` into `DraftRecovery`.
  Opening another window's draft makes a copy. Discarding a closed source
  requires confirmation and repeats the ownership and exact-version checks
  at the time of removal. A recovery copy can remove its unchanged source
  during save confirmation if it is closed then. Later ownership checks
  only update the offer. A draft matching the saved fields exactly is hidden
  from recovery while its stored text remains intact.

Existing `DraftDialog` editors ask whether to keep editing or discard on Cancel,
Escape, or Close. Leaving the page retains their draft for recovery, and
sign-out lists it for the author.

The hook listens for store events. `written` reports a new local draft,
`storage` reports a change in durability, `rebased` preserves edits after
a structure change, and `failed` supplies the draft
that remains. `saved` reports the submitted snapshot and, when there is
newer input, its previous version and the rebased current snapshot.
`remote` supplies a revision hint. The hook reads the record and acknowledges
an exact match before clearing its own draft. This also reconciles a lost
answer when a later read confirms the submitted fields.

| Event                                     | What is stored afterwards                                                                         | What the author sees                                                                       |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| Type, navigate away or reopen             | The latest edits are stored at each input. An eligible draft is sent on blur, close or reopen.    | The outline marks unsent drafts, including those of closed nodes.                          |
| Confirm a save while more text is typed   | The store removes the confirmed snapshot and rebases the newer changes.                           | Later typing remains visible and unsaved until its own confirmation.                       |
| Save is refused or its outcome is unknown | The latest text is kept. A definite validation refusal permits a later change to resume autosave. | An unknown outcome pauses autosave and requires checking before retrying.                  |
| Save a copy from another window           | A confirmed save removes the exact source only if its owning window is closed.                    | A live editor keeps its own text. Once a closed source is removed it is no longer offered. |
| Discard or cancel                         | Only the chosen draft is removed after explicit intent.                                           | A failed removal leaves its text available.                                                |
| Refuse local storage                      | The latest text stays in memory.                                                                  | The editor shows the failure and the page vetoes reload.                                   |

### Prose editor example

The parent loads the record and store before mounting this editor, and passes
its modal state as `suspended`. The archive operation revision-checks the
current record, saves the losing text as a version, and returns the confirmed
winner. Keep both choices on that path. Call `flushDraft()` in the current
render's event handler so it sees the latest conflict state.

```tsx
import { ConflictDialog } from "./src/shared/ConflictDialog";
import { DraftRecovery } from "./src/shared/DraftRecovery";
import type { DraftScope, DraftStore } from "./src/shared/draft-store";
import { useDraftedRecord } from "./src/shared/useDraftedRecord";

type Prose = { body: string; revision: number };
type Choice = "mine" | "other";
type Labels = Record<
  "title" | "body" | "useAsBase" | "storageFailed" | "saveBlocked",
  string
>;

type ProseEditorProps = {
  record: Prose;
  scope: DraftScope;
  store: DraftStore;
  suspended: boolean;
  labels: Labels;
  load(): Promise<Prose>;
  write(body: string, revision: number): Promise<Prose>;
  archive(winner: Choice, mine: string, current: Prose): Promise<Prose>;
  useAsBase(confirmed: Prose): void;
  report(reason: string): void;
};

function ProseEditor(props: ProseEditorProps) {
  const { record, scope, store, suspended, labels } = props;
  const editor = useDraftedRecord({
    record,
    scope,
    store,
    suspended,
    load: props.load,
    fields: ({ body }: Prose) => ({ body }),
    revision: (prose) => prose.revision,
    title: () => labels.title,
    merge: (prose, edited, revision) => ({
      ...prose,
      ...edited,
      revision: revision ?? prose.revision,
    }),
    write: (draft) =>
      props.write(draft.fields.body ?? record.body, draft.revision),
  });
  const { current, open, close, resolve } = editor.conflict;
  async function keep(winner: Choice, other: Prose) {
    if (
      !(await resolve((draft) =>
        props.archive(winner, draft.fields.body ?? editor.values.body, other),
      ))
    )
      throw new Error(labels.saveBlocked);
  }
  return (
    <>
      {!editor.draft && <DraftRecovery {...editor.recovery} />}
      {!editor.stored && <p role="alert">{labels.storageFailed}</p>}
      <label {...editor.fieldEvents}>
        {labels.body}
        <textarea
          value={editor.values.body}
          onChange={(event) => editor.update("body", event.target.value)}
        />
      </label>
      <button
        type="button"
        onClick={async () => {
          const result = await editor.flushDraft();
          if (result.status === "confirmed") props.useAsBase(result.record);
          else props.report(result.reason);
        }}
      >
        {labels.useAsBase}
      </button>
      {open && current && current !== "deleted" && (
        <ConflictDialog
          fields={[
            {
              label: labels.body,
              mine: editor.values.body,
              current: current.body,
            },
          ]}
          onClose={close}
          keepMine={() => keep("mine", current)}
          keepCurrent={() => keep("other", current)}
        />
      )}
    </>
  );
}
```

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
