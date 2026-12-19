# Backlog — postponed work and the decisions already made for it

> 中文摘要：这里记录被有意延后的工作，以及审查时已经定下的规则。等到要做的时候，从这里拆出正式的任务文件。这里的内容现在都不要实现。

Nothing here is to be implemented until it becomes a numbered task file. The notes under each item are constraints that task must respect.

## Next up

The order of work is in `docs/workflow.md`, "Current sequence". The working scope of this phase, set by the coordinator from the owner's goal of stopping before text becomes pictures, is finished text: a novel and a screenplay.

### Frontend shell and one-command start
The browser screens and portable Windows build are on main. The remaining Help flows, Docker packaging, and the accessibility pass and Chinese user guide are tracked in [the frontend build order](../design/frontend.md#13-build-order).

### Minimal writing workbench
The scene planner, writing settings, and backend for drafts, versions and scene writing are on main. The browser editors and run views follow [the workbench build order](../design/scene-workbench.md#14-build-order).

### Text outputs
The layout stores and bundle version 3 are on main. The novel renderers, manuscript import and screenplay work follow [the text output build order](../design/text-outputs.md#12-build-order).

### Extraction experiment
`docs/design/story-layer.md` section 8. Needs no code. It now gates `facts`, `scene_refs`, `knowledge_events` and `threads`, and the scene status `final`, not the `scenes` table (section 11 of that document).

## Done so far (for orientation; the task files hold the detail)

- `docs/design/story-layer.md` is **approved** (PR #4). Its build-order step 1 is merged: Task 005 project settings and rules, Task 006 entities, Task 007 idea pool.
- `docs/design/outline-and-assist.md` is **approved** (PR #22). Its build-order steps 1–5 are merged:
  - Step 1: Task 009 outline nodes. Step 2: Task 010 export, import and settings `tags`; Task 015 hardening.
  - Step 3: Task 011 (runner, runs and items, context and manifest, `free_question`) and Task 012 (adoption with the revision check, `import_outline`).
  - Step 4: Task 013 (`bridge`, `justify`, `ground_emotion`) and Task 014 (`enrich_cast`, roster; prompt v2 in PR #40). Task 016 is the interactive trial script.
  - Step 5: Task 017 (`stress_test`, `flesh_out`) and Task 018 (`arrange`, with the explicit order column for unplaced nodes).
- Not done from that design: steps 6–8, postponed (see "Decisions made on 2026-12-13").
- Merging a bundle into an existing project, and importing cards from free text, are left for later.
- Adoption records, undo and readoption are merged ([#54](https://github.com/winkyme24/inkstage/pull/54), [#60](https://github.com/winkyme24/inkstage/pull/60), [#65](https://github.com/winkyme24/inkstage/pull/65)). Outline revision checks and the oversized-bundle report are merged in [#50](https://github.com/winkyme24/inkstage/pull/50).
- The [task index](README.md) links the merged tasks and the work still open.

## Open follow-ups from the December reviews

### Reliability, transactions and data

- **Cancel active work on project deletion** ([#69](https://github.com/winkyme24/inkstage/pull/69)). Deletion interrupts the run and stops subsequent attempts, but lets an active provider attempt finish.
- **Order imported rules** ([#52](https://github.com/winkyme24/inkstage/pull/52)). Preserve bundle order when rule timestamps are missing or equal.
- **Exported text rejected on reimport** ([#50](https://github.com/winkyme24/inkstage/pull/50)). Decide how a bundle should represent stored control characters that the import validators reject, even when the bundle is within the size limits.
- **Deleted-card summaries** ([#69](https://github.com/winkyme24/inkstage/pull/69)). Return titles and the metadata needed to restore a card without loading and returning its full content.
- **Bulk layout writes** ([#101](https://github.com/winkyme24/inkstage/pull/101)). Make a save that leaves out many scenes at once fast while retaining grouping notices and exact reversals.
- **Save layout notices in the output screen** ([#101](https://github.com/winkyme24/inkstage/pull/101), [#107](https://github.com/winkyme24/inkstage/pull/107)). Show the notices and offer to return an opening mark through the ordinary layout save.
- **Outline trash paging and read cost** ([#66](https://github.com/winkyme24/inkstage/pull/66), [#88](https://github.com/winkyme24/inkstage/pull/88)). Bound the rows read when paging deleted roots and profile full-outline reads separately if serial tests reproduce the higher list latency.
- **Guard maintenance** ([#65](https://github.com/winkyme24/inkstage/pull/65), [#83](https://github.com/winkyme24/inkstage/pull/83)). Extend coverage of revision-changing writes only when the tests can track repositories reliably, and review SQLAlchemy compilation and traversal behavior when upgrading it.

### Adoption and assist

- **Describe the capped context accurately** ([#52](https://github.com/winkyme24/inkstage/pull/52)). Update the next arrange prompt revision to explain that the full-text context can contain fewer fragments than the input list.
- **Adoption preview reads** ([#60](https://github.com/winkyme24/inkstage/pull/60), [#65](https://github.com/winkyme24/inkstage/pull/65)). Replace the project write lock on the detail read with a consistent snapshot when both databases can provide the required view.
- **Old placement values on undo** ([#60](https://github.com/winkyme24/inkstage/pull/60), [#65](https://github.com/winkyme24/inkstage/pull/65)). Decide how to handle two older adoptions with the same saved order value and document the legacy exception. Distinguishing renumbering from a move also needs stable movement or neighbor history.
- **Deleted nodes referring to a created card** ([#69](https://github.com/winkyme24/inkstage/pull/69)). Revisit whether undo should remove a card that could still be needed if the author restores nodes from trash.
- **Adoption receipts and reuse** ([#108](https://github.com/winkyme24/inkstage/pull/108)). Highlight new outline rows after adoption and offer the edited wording as a starting point after undo.
- **Help layout at high zoom** ([#100](https://github.com/winkyme24/inkstage/pull/100)). Give Help enough space at 150% zoom while preserving keyboard and reading order.
- **Erased runs and manifests** ([#85](https://github.com/winkyme24/inkstage/pull/85)). Decide whether retained version manifests should keep instruction hashes after a run is erased.

### Accounts, provider settings and packaging

- **Bind credential ciphertext to its row** ([#53](https://github.com/winkyme24/inkstage/pull/53), [#58](https://github.com/winkyme24/inkstage/pull/58)). Bind it to the credential ID, owner, provider and URL on both creation and replacement. Decide whether to record when a key was replaced while keeping its usage history and cap.
- **Provider setup diagnostics** ([#59](https://github.com/winkyme24/inkstage/pull/59)). Give self-hosters consistent startup errors for invalid presets, model catalogue, pricing and policy entries. Keep existing preset translation keys if gaps later move to per-language text.
- **Provider URL and preset contracts** ([#59](https://github.com/winkyme24/inkstage/pull/59)). Cover abbreviated numeric hosts in offline validation and consider separating the file schema from the API response. Plan the xAI Responses path before the Chat Completions endpoint is retired.
- **Setup audit and coordination** ([#64](https://github.com/winkyme24/inkstage/pull/64)). Record whether the initial admin came from the launcher setup or CLI, and settle how setup coordinates with concurrent CLI account creation on PostgreSQL.
- **Setup write-lock timing** ([#64](https://github.com/winkyme24/inkstage/pull/64)). Check how to reject invalid setup tokens before holding the SQLite write lock without weakening the single-account guarantee.
- **Model-key cap wording** ([#78](https://github.com/winkyme24/inkstage/pull/78)). Make unreliable cap warnings visible even when a tier has no model, and explain what the known cost total can tell the author.
- **Media types and routing dependency** ([#56](https://github.com/winkyme24/inkstage/pull/56)). Add explicit GIF and WOFF types when the web build serves those assets, and recheck the private Starlette routing helper when upgrading it.
- **Portable package size and startup time** ([#91](https://github.com/winkyme24/inkstage/pull/91)). Measure bytecode compilation and which bundled CPython components can be trimmed on slower machines.

### Browser workflows and accessibility

- **Later outline and transfer features** ([#49](https://github.com/winkyme24/inkstage/pull/49)). The frontend design's follow-ups cover side-by-side comparison, a side view, drag and drop, automatic merge, large-outline windowing, bundle history, more shortcuts and a playground screen.
- **Frontend lint and translated errors** ([#55](https://github.com/winkyme24/inkstage/pull/55)). Add React Hooks checks, strengthen error-translation coverage and check computed locale keys against their full namespace and prefix.
- **Session and browser shell polish** ([#61](https://github.com/winkyme24/inkstage/pull/61)). Revalidate account identity across tabs, give screens their own document titles and consider a Vite development proxy.
- **Shared component keyboard behavior** ([#72](https://github.com/winkyme24/inkstage/pull/72), [#77](https://github.com/winkyme24/inkstage/pull/77)). Add menu type-ahead, finish screen-specific two-column layouts and decide where Escape needs confirmation for unsaved selections.
- **Short and zoomed layouts** ([#68](https://github.com/winkyme24/inkstage/pull/68), [#81](https://github.com/winkyme24/inkstage/pull/81)). Recheck the illustration height, and make the selected-card export view fit at 1366×768 on Windows during F17.
- **Transfer copy and filenames** ([#81](https://github.com/winkyme24/inkstage/pull/81)). Use the project name in download filenames and include localized genre, target form and strictness in the Markdown.
- **Outline draft keyboard order** ([#87](https://github.com/winkyme24/inkstage/pull/87)). Make Discard draft reachable by keyboard while the draft is still unsaved.
- **Idea-pool continuity** ([#89](https://github.com/winkyme24/inkstage/pull/89)). Carry focus forward after removal, restore sidebar state after navigation and show verification details once their supported shapes are defined.
- **Project settings and rules** ([#93](https://github.com/winkyme24/inkstage/pull/93)). Keep genre editing and keyboard save focused, correct the first-save and ended-session notices, and align the tool wording in F17. Server revisions and author-defined rule ordering are separate decisions.
- **Card editor and deletion** ([#103](https://github.com/winkyme24/inkstage/pull/103)). Decide where relations and extra fields belong, and warn before removing a card still referenced by the outline.
- **Ambiguous scene creation** ([#96](https://github.com/winkyme24/inkstage/pull/96)). Reload the scene list after a create whose outcome is unknown so the author can see whether it succeeded.
- **Scene planner polish** ([#102](https://github.com/winkyme24/inkstage/pull/102)). Improve direct placement and focus after moves, and explain missing links, missing cards and the hidden side of a reveal card. Confirm style-sample removal, validate empty samples and migrate the scene-name editor to the shared dialog.

### Workbench and text output trials

- **Later writing tools** ([#74](https://github.com/winkyme24/inkstage/pull/74)). Decide from the trial whether to add live text over SSE, seam smoothing, selection-based revision, a difference view or summaries of distant scenes.
- **Long projects and scene ideas** ([#74](https://github.com/winkyme24/inkstage/pull/74)). Measure the 20 MB bundle limit on a book with many versions, and design how to place an idea on a scene.
- **Earlier prose in model requests** ([#98](https://github.com/winkyme24/inkstage/pull/98)). Compare the cost and usefulness of sending whole paragraphs in plain text with the current JSON strings after the owner's trial.
- **Manuscript import review screen** ([#80](https://github.com/winkyme24/inkstage/pull/80), [#86](https://github.com/winkyme24/inkstage/pull/86)). Apply the settled accounting for front matter, corrected headings and acknowledged differences, and update the report when the author changes chapter choices.
- **Later formats and screenplay features** ([#80](https://github.com/winkyme24/inkstage/pull/80)). PDF, an EPUB cover, EPUB import, Fountain and Final Draft remain separate work. Revisit adaptation across scenes, episode outlines, and rich text only after the relevant trial.

### Extension points
`docs/design/extension-points.md` was **revised on 2026-12-14** (see "Decisions made on 2026-12-14"). Step 1 is now due: it is cut into three tasks in section 14 of that document (E1 loader and surface, E2 extension data, E3 extension screens). E1 and E2 get an architect final review; E3 is reviewed by the coordinator. E2 and E3 each depend only on E1. The frontend shell already carries the two seams built for it: the navigation registry and the features hook. `Payer` (section 3) comes when work on the hosted service starts.

### Background runner for multi-call actions
In-process asyncio tasks, status in the database, progress over SSE (`AGENTS.md` tech stack). The minimal form (polling, no SSE) is built (`docs/design/outline-and-assist.md` section 10, Task 011). Progress over SSE comes with the frontend.

## Postponed by the owner on 2026-12-13

### Design steps 6–8 of `outline-and-assist.md`
Still postponed, and since 2026-12-19 all core (`extension-points.md` section 1.1):
- `guide` with the genre decision lists.
- The router's `avoid` (task A1), cut before the second reviewer. `web_search` on a request with the `search` usage unit and citations, cut with `verify_online`.
- `review_logic`, `review_period`, reconcile, `verify_idea`, `verify_online`: designed with the review of a scene's text, which comes first (tasks 110 and 111), so that there is one set of reviewers.

### Organisations and team work
Not built now. No change is made to ownership or to the metering tables in preparation: every owned row keeps one user as its owner. When the owner reopens this, it starts with a design in this repository (`extension-points.md` section 6).

### Storyboard, image, audio, video
Core since 2026-12-19, with the model-layer capabilities they need ("Other capabilities" below). Still not started in this phase (owner, 2026-12-13); one design each when the owner reopens them.

## Later

### Admin console API
*Not built in this repository since 2026-12-14 (second round); kept as the record of the constraints decided on 2026-12-06.*
- HTTP endpoints for creating, disabling and re-roling accounts, and for reading the audit log.
- Every one of them applies the hard rules in `AGENTS.md` rule 4, in particular **target strictly below the actor**.
- **No endpoint exposes another user's creative content** (decided 2026-12-06). Usage reports show totals and metadata only.
- Record refused attempts as well as successful actions.
- User groups, if wanted, need their own table and design; nothing refers to groups today.

### API tokens
*Not built in this repository since 2026-12-14 (second round).*
For the "every feature has an API" promise. Add beside the cookie in `get_current_user`.

### Platform key pool and credits (hosted version)
An extension, outside this repository, attached through the `Payer` interface. Its design lives with that code. What the core's side of the interface must honour is in `docs/design/extension-points.md` section 3, and only there: the payer of an action is fixed when the action starts; the core computes the estimate; a payer never sees prompt or response text; the core's usage records are written for every payer; `close` is called once for every opened action, also after a failure or a restart.

### Provider extensions
- The shipped presets remain editable data. Each preset documents its known gaps, and the model layer keeps recording unknown usage as null (`AGENTS.md` rule 7).
- A native adapter for a provider (for example Google's own API) is a separate task, cut only when a compatibility gap actually hurts.
- Task 004 review: the `openai_compatible` adapter must use the Chat Completions endpoint, which these providers support, not the newer Responses API.
- A preset's `base_url` goes through exactly the same validation as a hand-typed one, at save time and at call time (architect, tasks 005–007 review).

### Other capabilities
Image, audio, video, 3D adapters and their units (`image`, `second`).

## Decision made on 2026-12-19: no feature locks

By the owner. Recorded in `docs/design/extension-points.md` sections 1 and 9 and `docs/design/personal-edition.md` section 1.1; it replaces the two rounds of 2026-12-14 below wherever they differ.

- **Every feature one writer can use is built in this repository**, for use with the writer's own model keys: AI review, automatic checking against the ledger, the AI crew, learning style and preferences, translation, advanced screenplay work, storyboard, images, comics, audio, video.
- **Payment covers only** the web edition's convenience and the AI usage it supplies, teams with administrators and compliance, a commercial licence for organisations that run Inkstage on their own server, and support. Those parts are extensions and are not built here.
- Nothing here checks a feature state, a plan or a balance, as before.

By the architect, in the same round:

- The review of a scene's text is the first of these features: [Task 110](110-review-logic.md) (backend, architect final review), then [Task 111](111-web-review.md) (screen). The setting reviewer, the second reviewer with reconciliation and the director follow as their own tasks.
- Order against the open boundary tasks: 110 merges before the migration baseline (P5); neither 110 nor 111 waits for P4, Y3 or A1; A1 is cut before the second reviewer.
- The "Review independence" and "Cost defaults" sections further down are working constraints again, for the second reviewer and the crew when they are designed here.
- Not changed: `AGENTS.md` rule 4 and `extension-points.md` section 7, rule 3 (no account reads another's creative content). Administration and compliance on a deployment with several accounts are extension work, and any change to those rules is a task of its own that waits for the owner.

## Decisions made on 2026-12-14, second round

By the owner, later the same day, replacing the first round where they differ. Recorded in `docs/design/personal-edition.md`, and only there:

- This repository is the **personal edition**: one person, their own computer, their own keys, no registration, roles or permissions. Accounts for several people and teams belong to the web edition.
- Earlier wording does not bind, because there are no users. What is written now must be true.
- The screenplay as merged stays in the personal edition. Advanced screenplay work, storyboard and later media are extensions *(replaced on 2026-12-19: they are core)*. Moving the existing screenplay out was considered and not taken.
- The core stays AGPL.

By the architect: one owner behind one identity interface, with isolation, sessions and the append-only mechanism kept whole; how the app opens without sign-in and what protects it; one migration baseline, once, before the first release; one page about the web edition. Tasks P1–P5 are in section 8 of that document.

Consequences for older entries in this file:
- "Admin console API" and "API tokens" under "Later" are **not built here**; they belong to the web edition.
- Under "Follow-ups from code review": the items on managing super admins and on lockout by email no longer apply once P2 and P3 are merged (no email sign-in, no tiers). The throttle on the start password and the rate limit in front of sign-in remain.
- `AGENTS.md` rules 4 and 5 are rewritten; the tier rules they held move with the account code.

## Decisions made on 2026-12-14, first round

By the owner: Inkstage is open core. The decisions and the two lists are in `docs/design/extension-points.md` sections 1 and 9, and only there. In short: everything merged stays in this repository under the AGPL, and is never locked on the desktop package or a self-hosted server; the manual story ledger will be built here; what a hosted service needs is an extension in a private repository. *Replaced on 2026-12-19:* this round also placed AI review, automatic checking, learning, translation and media outputs in extensions offered only on the hosted service; they are core now (see the decision of 2026-12-19 above).

By the architect, in the same round: the placement of the work the owner did not name one by one (`extension-points.md` sections 1.1 and 9); how an extension's screens join the web app (section 12); the changes to the extension interface (sections 2, 4, 5, 10, 11 and 13). `story-layer.md` section 12 and the notes in `outline-and-assist.md` follow from them.

The designs of extensions are not kept in this repository. Two sections further down, "Review independence" and "Cost defaults", were written for the crew and the review panel; since 2026-12-19 those are core again and the two sections apply to their designs here. The per-scene budget and the estimate before a run are built in the core and stay.

## Decisions made on 2026-12-13

By the owner, after a review of the foundation and the overall architecture by three models. The review's conclusion: keep the foundation as built; put the safety of the author's work first; let real work on a real story decide what is built next.

- **Team collaboration is not built now.** See "Organisations and team work" above. (2026-12-14: when built, it is offered through an extension.)
- **Steps 6–8 of `outline-and-assist.md` are postponed.** A minimal writing workbench comes first and is tried on real work.
- **An alternative plot line** is handled, for now, by exporting the project and importing it as a new project. No branching inside a project.
- **This phase ends before text becomes pictures.** Storyboard, image, audio and video are not started. From this goal the coordinator has set the working scope of the phase: finished text, meaning a novel and a screenplay.
- **Roles and the merge rule** are in `docs/workflow.md`: the coordinator merges once the required review and CI have passed. Designs merge the same way and the coordinator then tells the owner in plain language. Product direction, money, licensing, promises to users, the visual direction and any weakening of a non-negotiable rule in `AGENTS.md` wait for the owner.

By the architect, in the same round (reasons are in the documents named):

- **Adoption gets its own record and an undo** (`docs/design/adoption-undo.md`). Chosen over a general change log and over undo by per-node revision history.
- **A minimal workbench may create `scenes` and `scene_versions` before the extraction experiment**, on conditions (`story-layer.md` section 11). The experiment is not required before these two tables: neither outcome of the experiment changes those two tables, and the workbench's use supplies the experiment's material.
- **Outline nodes and scenes are many-to-many**, stored as a link table (`story-layer.md` section 11).
- **Extension points step 1 comes later than the frontend shell**, with two frontend seams now (see "Extension points").
- **The Windows package comes before Docker** in the one-command start work.
- **Not taken up:** moving every id to UUIDv7 and a global increasing clock. They would widen the ordering question instead of settling it, and touch authentication.

Left open, to be decided when cut:

- **A wording edit to an anchor blocks adoption.** Any edit to the anchored node, even a corrected typo, makes every option of an earlier run answer `assist.anchor_changed`, and the author must pay for a new run. Two remedies were proposed: tell fields apart (a change of wording is not a change of place or state), or let the author confirm and adopt anyway, as is already done for changes around the anchor. The architect leans to the second, limited to edits of content: the server cannot judge whether a rewrite is small, the author can, and once undo exists a wrong adoption is cheap to take back. It needs the manifest to record the anchor's parent and neighbours so that a move still refuses. Decide after adoption undo is merged, from how often the trial runs into it.
- **Test failures on Windows.** Failing tests were reported on Windows, in differing numbers. Reproduce on a clean checkout and find the cause before deciding whether anything in the suite or the code needs to change. CI (Linux, both databases) is green.

## Decisions made on 2026-12-06 (constraints for the tasks above)

### Contributor agreement: CLA
- Outside contributions require a **licence-grant CLA**: contributors keep their copyright and grant the project owner the right to license their contribution under other terms as well. Not a copyright assignment.
- The open-source edition stays under AGPL-3.0. This promise is stated in the README.
- Before the first outside PR is merged: have the CLA text reviewed by a lawyer, add `CLA.md` and `CONTRIBUTING.md`, and enable a CLA-signing bot on pull requests. Until then, outside PRs stay unmerged.

### No access to user content
See `AGENTS.md` rule 4. Compliance review for a hosted deployment, if ever needed, is a separate off-by-default setting: disclosed in the terms of service, every access visible to the affected user.

### Review independence (scene workbench)
- Hard rule: the writer and the reviewer are never the same model call, and the reviewer never sees the first reviewer's verdict or reasoning before forming its own.
- A different vendor is preferred, not required. Three levels, chosen automatically from the user's credentials and shown next to every review result:

| User has | Second review by | Label |
| --- | --- | --- |
| keys for two vendors | the other vendor | cross-vendor |
| one vendor, two models | the other model | same-vendor |
| one model | a separate call of the same model | single-model |

- No level blocks the run. The UI may suggest adding a second vendor.
- "Logic and aesthetics reviewed by Claude" is a default in `models.yaml` roles, not a rule.

### Cost defaults (scene workbench)
- Actors use the `fast` tier; reviewers and the writer use `strong`. All configurable.
- A per-scene budget (default 2 USD, per project) and an estimate shown before a run.
- Full review only for the versions the author shortlists; the other versions get a hard-flaw check on the `fast` tier.
- Default batch: two expected versions plus one surprise. A cap on dialogue rounds.
- Character cards and scene setup are sent as a cacheable prefix.
- **Before building the workbench:** run one real scene by hand through the playground (Task 004) and replace the planning estimate (about 0.5M input and 35k output tokens per scene) with measured numbers.

### Project plan
The plan document is at v0.4 and reflects everything above. Where the plan and this repository disagree, the repository wins.

## Follow-ups from code review (coordinator)

- **Expired sessions** (from Task 002): rows past `expires_at` are never purged. Delete them on login or with a CLI command.
- **Profile locale error** (from Task 002): `PATCH /api/me` with an unsupported locale should return `validation_failed` with the field in `params`, like other validation errors.
- **Lockout used against the owner** (architect, Task 002): anyone who knows the admin's email can keep it locked out. Before exposing the server to other users: key the throttle on email + client address or use growing delays instead of hard lockout, and add a CLI command to clear a lock.
- **Unauthenticated argon2 work** (architect, Task 002): the Docker/deploy task puts a per-address rate limit in front of `/api/auth/login`.
- **Managing super admins** (architect, Task 002): the admin-console task hard-requires `admin` for these routes; no configurable permission.
- **Forced password change** (architect, Task 002): reject reusing the current password.
- **Relationships to owned models** (from Task 003) — **decided**: no `relationship()` from a non-owned model to an owned model. The rule is in `AGENTS.md` rule 3 (PR #9) and enforced by the metadata test added in PR #8.
- **Pasted keys with whitespace** (from Task 003): strip leading and trailing whitespace from a credential key on create.
- **IPv6 forms embedding IPv4** (from Task 003, for Task 004): the architect confirmed that on the Python version used, 6to4 and NAT64 forms are already rejected without the override (`is_private` / `is_reserved`). Task 004's call-time check keeps a test for them so a Python upgrade cannot silently change it.
- **Route completeness** (architect, Task 003) — **assigned to Task 005 §4**: every route in `app.routes` is either exercised by the isolation suite or on an explicit allow-list of routes that return no owned data; the registry describes nested resources.
- **Bind ciphertext to its row** (architect, Task 003; in Task 004 or right after): someone with database write access but without the master keys could copy a victim's ciphertext into their own credential, or point a victim's `openai_compatible` credential at their own server, and receive the key on the next call. Authenticate `id`, `owner_id`, `provider` and `base_url` together with the key (include them in the encrypted payload and compare on decrypt).
- **Link-local under the override** (architect, Task 003): with `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`, `169.254.169.254` and `fe80::/10` are still accepted. Block link-local even under the override: local models never live there, cloud metadata does.
- **Cap precision** (architect, Task 003): a `monthly_cap_usd` with more than nine decimal places is rounded, so a tiny positive cap can become zero and block everything. Reject it with `validation_failed` instead of rounding.
- **DNS timeout** (architect, Task 003): save-time `base_url` validation resolves DNS without a timeout. Add one, and treat a timeout as invalid.

## Deployment checklist (before the first real use on the server)

- **OpenAI live check — done 2026-12-06:** three calls (non-streaming, streaming with reasoning, `openai_compatible` through the pinned transport) recorded 32 input and 171 output tokens, exactly matching the OpenAI usage page.
- **Anthropic live check** (deferred by the owner from Task 004 on 2026-12-06): one non-streaming and one streaming call per Claude model in the catalogue, one with `temperature` set; compare tokens and cost with the Anthropic console. If a model rejects `temperature`, the adapter raises `NotSupported` before sending.
- **One-command smoke test**: add `python -m app.cli smoke-test` that logs in as a given user, calls each configured credential once (non-streaming and streaming) through the router, and prints pass/fail with recorded tokens and cost, so live checks no longer need manual steps.

## Follow-ups from the Task 004 review (architect)

- **Cap check cost:** aggregate in SQL (sum of known costs plus a count of unknown-cost calls) before the workbench makes thousands of calls a month.
- **403 is not always a dead key:** only 401 marks a credential `invalid`; a 403 (model not enabled, region, WAF) fails over without invalidating.
- **Pinned address fallback:** try the validated addresses in order on connect failure, not only the first (IPv6 that resolves but does not route).
- **Outbound proxy:** an explicit proxy setting for the two official adapters, for self-hosters who can only reach the APIs through a proxy (`trust_env` stays off for pinned calls).
- **Distinct error when every key was skipped** (over cap, disabled), instead of `ai.all_credentials_failed` with an empty list.
- **HTTP client per call** costs a TLS handshake each time; pool per credential when the workbench needs it.

## Follow-ups from the Task 005 review

- **NUL characters in user text** (architect): rule text rejects `\x00`, but project names and other plain string columns do not; on PostgreSQL that is a 500 instead of `validation_failed`. Define one shared text type for user-entered strings and use it everywhere.
- **Derived coverage for singleton sub-resources** (coordinator, architect): settings and the metering routes are added to the covered set by hand. Let the isolation registry describe them so their coverage is derived like the rest.
- **PostgreSQL suite over one minute** (coordinator, architect): about 63 s at Task 005. Bring it back under a minute before Tasks 006–007 add more generated tests (e.g. one migrated schema per session with truncation between tests, or parallel runs).

## Follow-ups from the Task 006 review

Done:
- **`usage_events` insert-or-replace hole** (architect, PR #16 review point 2): fixed by migration `0007`, which recreates the SQLite trigger with `unique_key=("call_id", "unit")`, and by the completeness test derived from model metadata (`AGENTS.md` rule 5).

Later (architect):
- **Writes without the project lock are possible by construction.** `EntityStore.for_project(lock=False)` returns an object with `create` / `replace` available. The store should remember whether it holds the project lock and refuse writes when it does not. Do it the next time this file is touched (Task 007 or the trash feature).
- **Undelete must re-check place cycles.** A chain through a deleted place is treated as ended, so a cycle can exist "through" a deleted node and is harmless while it stays deleted. The future trash-and-restore feature must run the place-chain check when it brings an entity back.
- **N+1 on entity lists.** `output()` resolves references with one query per entity; resolve them per page in one batch when lists grow.

Later (coordinator):
- **Record where a restore came from** (`restored_from` on the revision row): the history list cannot tell a restore from an edit today. Useful for retcon analysis (design D4).
- **Search cost.** Entity `q` search scans the project in batches on every request; fine at hundreds of entities, revisit before projects reach thousands.
- **One write-session pattern.** The project-level write dependency from Task 006 and the backlog item "immediate session for non-GET requests on SQLite" become one pattern used by every non-GET route.
- **`extra_fields` keys** have no length limit or NUL check; cover them with the shared text type (Task 008 item 2).

## Follow-ups from the Task 007 review

- **Lock object from `project_writer()`** (architect): stores declare that they hold the project lock with a constructor flag (`locked=True`). When a third store appears, `project_writer()` should yield a lock token that only it can create, and stores accept only that token.
- **Rename `ideas.check` → `verification`, and add the list index** (architect, coordinator; **assigned to Task 011**): `check` is a reserved word. Rename it in the migration that adds `assist_runs` / `assist_items` (design `outline-and-assist.md` §7, end), and add the index `(project_id, created_at, id)` on `ideas` in the same migration.

## Follow-ups from the Task 008 review (architect)

- **Test cleanup must not hit the wrong database:** the PostgreSQL cleanup fixture truncates every table with the append-only triggers disabled. Refuse to run unless the database name contains `test`.
- **Keys that always answer 403** are tried first on every call and fail over each time. When the workbench makes many calls, remember a recent 403 per credential for a few minutes and try it last.

## Follow-ups from the Task 013 review

- **Undo of an adoption that changed the anchor** — **designed**: `docs/design/adoption-undo.md`. Undo restores a fixed anchor's earlier state and brings a replaced gap back, and its section 5 makes "undo, then adopt again" complete. Note the change it makes to today's behaviour: deleting an adoption's nodes by hand no longer makes the item adoptable again; the undo does.

## To watch in the owner's trial (design §15)

- **Two-ended `bridge` with the author's own nodes between the ends:** adoption puts every new node after the start and before the existing nodes. If the trial shows options that only hold when the new nodes are interleaved with the existing ones, an option must be able to say where each new node goes relative to the existing nodes.

## Decisions after the Task 014 review (architect, 2026-12-07)

- **Side-line nodes may name the new figure:** yes; done in `enrich_cast` prompt v2 (PR #40).
- **Explicit order for unplaced nodes — goes into the `arrange` task (design step 5).** Add a nullable integer column to `outline_nodes` for the order of unplaced nodes (add-column-only migration, allocated with gaps like `position`); unplaced nodes are listed by it. Remove the two stopgaps it replaces: the microsecond `created_at` offsets in adoption (`_create_unplaced`) and the ordered ids in bundle import. The bundle format does not change. Because it has a migration, that task's Review line is "coordinator review, then architect final review".
- **Roster order for large projects** (Task 014 open question 2): later, prefer cards relevant to the anchor's span over creation order when a project has more than 300 characters and factions.
