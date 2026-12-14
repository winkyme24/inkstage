# Frontend and one-command start — design

> 中文摘要：这份文档规定网页界面的结构，以及"双击一下就能在自己电脑上用起来"的做法。只定结构，不定长相；长相由最后一节的"视觉任务书"交给三位设计师各自独立出一版，由所有者挑。
>
> - **界面以脉络为中心。**进入一个项目，看到的就是脉络；卡片、点子池、项目设置、导入导出都围着它。求助、看方案都在脉络这一屏完成。
> - **"采纳"和"撤销"一起上线。**能把方案写进脉络的按钮，要等撤销功能合并之后才出现在界面上；在那之前可以求助、看方案、放进点子池。
> - **第一版包含：**登录、项目列表、脉络（含现有的全部求助工具）、卡片、点子池、项目设置与规则、模型密钥与用量、导入导出。场景工作台之后单独设计，这里只给它留好位置。
> - **第一次使用不需要打开终端：**启动后浏览器自动打开，在网页里建账号、填模型密钥、选模型。选模型不需要手改配置文件，因为每把密钥本来就可以自带"快档 / 强档用哪个模型"。
> - **启动：**一个启动器负责建数据目录、生成主密钥、备份并升级数据库、启动服务、打开浏览器。先做给 Windows 用的免安装压缩包，Docker 排在它后面。
> - **主密钥丢了不会丢稿子，也不会打不开。**主密钥只用来加密模型密钥；丢了，启动器会说明情况、换一把新的照常启动，只需要把模型密钥重新填一遍。
> - **没保存的文字不会被悄悄删掉。**包括退出登录的时候：要么先存好，要么先问。
> - **2026-12-14 修订：**个人版只有一位主人，计划改成双击就打开、不用登录；下文里的登录页、账号页和第一次使用的"建账号"一步，按 `personal-edition.md` 第 2 节和任务 P2 改掉。在 P2 合并之前，下文描述的仍是现状。
> - **现在只在本机用，但不堵死以后上线。**
> - 文档列出了挡路的后端缺口（15 项）和最小补法，以及按 PR 切好的施工顺序。
>
> 已经定下的事和还要所有者定的事在第 15 节。

Status: **proposed**; approved when this PR is merged. Author: architect. Tasks are cut from section 13.

All examples are invented (`AGENTS.md` rule 1).

## 1. Scope

This phase ends at finished text. The interface covers what the backend can already do, on screen, for one author on their own machine.

**First version:** sign-in, project list, the outline with every existing help tool, adoption together with its undo, cards, the idea pool, project settings and rules, model keys and usage, import and export, first-run setup.

**Not here:** the scene workbench (its own design; section 4.9 reserves its place), storyboard and other media outputs, organisations, `guide`, the passage reviews, online verification, the admin console, API tokens. Nothing in this design makes them harder.

**Who it is for today:** one author who writes in Chinese, is not a programmer and works on Windows. That fixes three priorities: the default path never needs a terminal or a hand-edited file; every message is in plain Chinese; nothing is lost when something goes wrong (a failed save, a closed tab, a restart, a lost key file).

**Later hosting must stay possible.** Section 9 lists what the local start assumes and how each assumption is lifted.

## 2. Principles

1. **The outline is the home of a project.** Every other project screen is reached from it and returns to it. Help is started from a place on the outline and its results are read beside that place.
2. **The author's text is never lost silently.** An edit is either saved, or visibly unsaved and kept until it is saved or the author discards it. No part of the interface deletes unsaved text on its own.
3. **Nothing is written without the author's act, and what a tool wrote can be taken back.** Model output is shown as proposals; only adoption writes, and adoption is offered only where undo exists (section 4.1). The interface never adopts, dismisses or re-runs on its own.
4. **Money is shown honestly.** A cost is the server's number or the word "unknown", never a client estimate (`AGENTS.md` rule 7). A limit that cannot work is not shown as if it did.
5. **The backend is the authority.** Limits, validation and translated error messages come from the server. The client repeats a limit only to warn early, and takes the limit from the generated API types.
6. **One way to do each shell job.** One API client, one error handler, one run poller, one draft store. Screens do not write their own.

## 3. Screens and movement

### 3.1 Map

| Route | Screen | Backend |
| --- | --- | --- |
| `/setup` | First-run setup (section 8), while no account exists | new, section 7 |
| `/login` | Sign-in | `POST /api/auth/login` |
| `/password` | Forced or voluntary password change | `POST /api/auth/password` |
| `/projects` | Project list; create, rename, delete, import a bundle | `/api/projects`, `/api/projects/import` |
| `/p/:project` | **Outline** (the project's home) | `/outline/nodes`, `/assist/runs`, `/assist/adoptions` |
| `/p/:project/cards`, `…/cards/:entity` | Cards | `/entities` |
| `/p/:project/ideas` | Idea pool | `/ideas` |
| `/p/:project/settings` | Project settings and rules | `/settings`, `/rules` |
| `/p/:project/transfer` | Export (and where to import) | `/export` |
| `/p/:project/scenes` | **Reserved** for the scene workbench | — |
| `/me/keys` | Model keys and model choice | `/api/me/credentials` |
| `/me/usage` | Usage and cost | `/api/me/usage` |
| `/me/account` | Display name, interface language, password, sign out | `/api/me`, `/api/auth/*` |

History routing; the server answers any non-`/api` path with the app (section 7, G1). A URL always identifies the project and, on the outline, the selected node and the open run (`/p/:project?node=…&run=…`), so a reload or a second tab lands in the same place.

### 3.2 How the author moves

```
first start ─► /setup ─► /projects ─► /p/:project (outline) ◄─► cards · ideas · settings · transfer
                              ▲                 │
                              └── /me/keys · /me/usage · /me/account (from anywhere)
```

- After sign-in the author lands on the project they last had open, or on the project list when there is none.
- Inside a project the outline stays one step away from every screen, and returning to it restores the selection and scroll position.
- The account screens are outside projects and return to where the author came from.

## 4. The screens

Regions are described by what they do. Where they sit and how they look is for the visual direction (section 14).

### 4.1 Outline

Four regions:

1. **Tree** — the placed nodes, up to four levels, in the author's order. Each row shows title, state (`fixed` / `rough` / `open`), pin, whether it came from an adoption, and a marker when a help result refers to it.
2. **Unplaced** — fragments without a position, in their explicit order. A node moves between tree and unplaced in both directions.
3. **Node** — the selected node: title, body, purpose, state, pin, the cards involved. Edited in place (section 6.7).
4. **Help** — start a tool, watch a run, read results, adopt, undo. Also the history of runs and of adoptions for this project.

**Selecting an anchor.** A tool's anchor decides which tools are offered:

| Selection | Anchor sent | Tools offered |
| --- | --- | --- |
| Nothing | `{}` | `arrange`, `enrich_cast`, `stress_test`, `import_outline`, `free_question` |
| One node | `{node_id}` | `justify`, `flesh_out`, `ground_emotion`, `free_question` |
| A stretch between siblings (from one node to a later sibling, or an insertion point) | `{parent_id, after_id, before_id}` | `bridge`, `enrich_cast`, `stress_test`, `import_outline`, `free_question` |

A tool that cannot run on the current selection is shown disabled with the reason ("choose two nodes to bridge between"), not hidden: the author should learn what exists. The table itself comes from the server (G14), so the client does not keep a second copy of it.

**Tool inputs.** `bridge`, `flesh_out`, `ground_emotion`, `enrich_cast`, `stress_test`, `arrange`: an optional note. `justify`: what must be true (required) and what it is for. `free_question`: the question, and whether options are wanted. `import_outline`: pasted text up to 30 000 characters, with a warning above 12 000. Every tool also takes selected cards and the `auto_context` switch, shown as "also send these cards" and collapsed by default.

**Results, by item kind:**

- **Option** — title, expected or surprise, the proposed nodes, then the reasons in fixed order: holds because, draws on, does, sets up, costs, conflicts with. `conflicts_with` is never collapsed when it is not empty. `justify` adds why it happens, why it lasts and the kind of cause; `enrich_cast` figures add the figure's fields and its proposed card.
- **Answer** — text (`free_question`, and the gap reading of `enrich_cast`).
- **Finding** (`stress_test`) — check, severity, problem, suggestion, and the node or nodes it concerns; choosing a finding selects those nodes in the tree.
- **Ordering** (`arrange`) — shown as a preview of the outline with the moves applied, each move with its reason; leftovers and idea notes listed below.

On wide windows the options of a run are side by side. They stack in order on narrow windows. Each card shows the title, flavour, node count and first reason, and one option can be opened in full. Every item can be given a state (`dismissed`, `ignored`, `fixed`) and a note; these are the author's record and are saved with `PATCH …/items/{id}`. The client never sets `picked` itself: whether an item was adopted is read from its adoption record.

**Adoption comes with undo, not before it.** Adopting is the one act by which a model's proposal becomes part of the story, and until `docs/design/adoption-undo.md` is built it can only be reversed by hand. So no control that adopts is shipped before the undo endpoint is merged (section 13: F9 depends on it). Before that, the author can run every tool, read and annotate the results, and send an option to the idea pool.

Adoption is a visible two-step act: *review, then write*.

1. The author opens an option for adoption. Its nodes become an editable draft: change text, state, pins and cards, delete a node, reorder.
2. Adopting an `enrich_cast` figure creates exactly one card. The author can edit that card before confirming, and draft nodes refer to it by its local key (`new:0`).
3. The dialog says where the nodes will land (see the table in section 5). Confirming sends `POST …/adopt`. On success the new nodes are highlighted in the tree, and the result carries a visible **undo**.
4. `assist.outline_changed` (409): the interface names the nodes that changed since the run started and asks once whether to adopt anyway; yes re-sends with `accept_changes: true`.
5. `assist.anchor_changed` (409): adoption is impossible at that place. The draft is kept; the author can send it to the idea pool or run the tool again. The client does not write the nodes by another route, because that would bypass the adoption record.
6. `assist.already_adopted`: the item is shown as adopted, with a way to its adoption.
7. `assist.not_adoptable`: some results have no place to land — the options of a `free_question` asked about the whole outline, and options on an unplaced node. For these the adopt control is absent and a line says why ("ask this at a place on the outline to be able to adopt it").

For node tools the dialog offers "mark this node as settled" (`fix_anchor`). For `arrange` the draft is the list of moves, each of which can be dropped before confirming.

**Undo.** The help region lists adoptions newest first (`GET …/adoptions`): tool, time, and what each did in counts. Opening one shows its preview: what an undo would remove and what it would leave. Undo sends `POST …/adoptions/{id}/undo`. On `409 assist.adoption_edited` the interface names what the author has changed since and asks whether to undo the rest (`keep_edited: true`); it never offers to remove edited content. After an undo the item can be adopted again, and so can the other options of the same run.

**From a finding.** "Make this a hole" creates an `open` node at that place; "find a way" starts `bridge` or `justify` with the finding's nodes as anchor and its problem as the note. Both are ordinary calls made by the client and are the author's own writes; the finding is then marked `fixed` or left open by the author.

**To the idea pool.** Any option can be sent to the idea pool (create idea, then mark the item `dismissed`). A finding the author rejects on principle can be turned into a project rule from the same menu.

**Runs.** The history lists runs newest first with tool, status and time; the anchor's title and the cost appear when G13 is built and until then only in the opened run. Deleting a run says plainly that its content is erased, that adopted nodes stay and can still be undone, and that copies of the database made before the deletion (section 9.6) still contain it.

### 4.2 Cards

List by kind (character, place, faction, item, lore) with search; one card at a time with its kind-specific fields, aliases, provenance, sources, the `secret` flag and extra fields. Saving sends the card's `revision`; a note for the history is optional. History lists revisions, shows a past one, and restores it. Relations and place parents are chosen with a search picker; a reference that reads as missing is shown as missing, not hidden.

### 4.3 Idea pool

A fast capture box that is always reachable inside a project (one field, Enter to save), a list filtered by status, tag and text, and tag counts. An idea can be turned into an unplaced outline node (create node, then mark the idea as the author chooses). The period check and online verification are later; the `verification` field is shown when present and otherwise takes no space.

### 4.4 Project settings and rules

Settings form: theme, genres (up to five, with a name when "other" is chosen), tags, target forms, logic and setting rigour, plus project name and writing language. Rules: a list with add, edit and delete, each rule optionally limited to one check. The settings document is saved whole (`PUT`).

### 4.5 Model keys

Per key: provider, label, masked key, base URL (compatible providers only), the model for the fast tier and for the strong tier, priority, monthly cap, status. The screen states once, in plain words, where keys are stored and that whoever holds both the master key and the database can read them (`AGENTS.md` rule 6).

**Both models are required.** A tier left empty falls back to the catalogue, whose entries are placeholders in the default setup, so the form does not let a key be saved with one tier blank.

**Adding and testing.** A key can only be tested once it is stored, because the test call names the credential. The one button is therefore **"Save and test"**:

1. `POST /api/me/credentials` saves the key.
2. Small calls follow through `POST /api/playground/generate`, one for each model in turn, fast then strong (`credential_id` + `model`, a fixed prompt, a few output tokens). The two ids can fail separately, so each gets its own result line: passed with the measured cost, failed with the reason, or not tested.
3. A failed call answers in one of two ways, and the screen handles each:
   - `502 ai.all_credentials_failed`, with the cause in `params.errors` — the provider refused the key, limited the rate, or failed (for a rejected key: `AuthFailed`). The screen maps those causes to plain sentences — key rejected, rate limited, provider unreachable or failing — and never shows the generic "no credential could complete the call".
   - `422 ai.invalid_request`, with empty `params` — the provider did not accept the request. This is what an unknown model name produces, but the server cannot tell that case from any other rejected request, so the screen claims no more than is known: "the provider did not accept this request; check that the model name is right". It does not mark the key as bad.
   **If the first call shows that the key was rejected, the second call is not made**: it could only answer `ai.no_usable_credentials`. Its line reads "not tested". After an `ai.invalid_request` on the first model the second is still tested, because the key itself may be fine.
4. A rejected key is marked `invalid` by the server. The screen shows it as "did not pass" and offers **"Replace the key"**, not "test again": pressing test on an invalid key can only answer `ai.no_usable_credentials`.

The button says that it makes two small billed calls. Nothing is tested without the author pressing it.

**What can be changed afterwards.** Label, the two models, priority, cap and status, as today; and, with G10, the key itself. Replacing the key sets an `invalid` credential back to `active`, and the screen then runs the test again. **The base URL of a stored key cannot be changed**, by design: a stored key must never be redirected to another server. To use another address the author adds a new key.

**Keys that can no longer be read.** After a lost master key (section 9.4) the stored keys cannot be decrypted. The list marks each such key "can no longer be read" (G11) with two actions: replace the key, or delete it. Until the author does either, the router skips it (G11), so a new working key works at once.

**The monthly cap.** Calls of unknown cost do not count towards a cap. With the default configuration no model has a price, so a cap would never stop anything. The screen therefore:

- shows, beside the cap field, whether the two models of this key have a price; when either has none it says "this limit cannot work for a model without a price" and explains where prices are set (G6);
- shows `cap_unreliable` from the list as a warning on the key ("some calls this month had no known cost; the limit did not count them");
- never presents the cap as a guarantee: it is a brake on known costs and can be overshot by calls in flight.

**Deleting** a key wipes its ciphertext and keeps the record for the usage history; the dialog says so, and adds that copies of the database made before the deletion (section 9.6) still hold the encrypted key.

The playground as a free-form screen is not in the first version; nothing here needs it.

### 4.6 Usage

The month's totals by key and by model, and the list of actions with their calls. Every total is shown as "known cost, plus *n* calls of unknown cost"; an unknown is never drawn as zero. Amounts arrive as decimal strings and are displayed as they are; the client does no arithmetic on money. The Task 030 usage API supplies the month total and the labels of deleted keys (G5b).

### 4.7 Import and export

Export: Markdown or bundle; whole project, one node with its subtree, or selected cards. The file is downloaded by the browser from `GET …/export`. The screen says what is never exported (keys, usage, adoption records).

Import: a bundle is imported from the project list and always becomes a **new** project; the result screen lists dropped references, using names found in the bundle, or the field name and short id when no bundle name is available. Outline text from elsewhere is pasted on the outline screen through `import_outline`. The transfer screen points to both so the author finds them from either side.

### 4.8 Deleting, and the trash

Deleting an outline node removes its whole subtree. The outline UI ships with a way to restore a node or subtree (G8a, with F7): after deletion the interface offers "put it back" and keeps the subtree in "recently deleted". Cards, ideas, rules and projects have paged trash lists and restore endpoints (G8b). Their trash views land in F16. A project deletion dialog also offers "export first".

### 4.9 The place kept for the scene workbench

- Route `/p/:project/scenes` and a slot in the project navigation, added by the workbench's own tasks. The navigation is built from a registry (section 10), so nothing in the shell changes.
- The node region has a named slot below the node's fields, "written as", where the workbench will list the scenes that realise the node and offer "write this".
- The shell layout supports a **focus mode** (one region takes the whole window, navigation collapses) because writing needs it; the outline uses it for the node editor.
- The run poller, the draft store and the conflict dialog are generic over resource type so the workbench reuses them for scenes and long actions.

No placeholder screen and no disabled menu entry is shipped before the workbench exists (the README stays honest).

## 5. First version of each tool on screen

| Tool | Start from | Result | Adopt writes |
| --- | --- | --- | --- |
| `import_outline` | Empty outline (the main call to action), or an insertion point | The author's text cut into nodes, shown as a tree draft | Nodes at that place |
| `free_question` | Anywhere | Answer; options if asked | As `bridge` on a stretch, as the node tools on a placed node. **Not adoptable** when asked about the whole outline or on an unplaced node |
| `bridge` | A stretch | 3–5 options | Nodes between the two ends |
| `justify` | A placed node | 3–5 options with the two "why" fields | Children of the node; may settle it |
| `flesh_out` | A placed node | 2–3 options of 3–7 beats | Children of the node |
| `ground_emotion` | A placed node | 3–5 options | Children of the node |
| `enrich_cast` | A stretch or the whole outline | Gap reading, 3–5 figures | The figure's card and its side-line nodes: at the stretch, or as **unplaced** nodes when the whole outline was asked about |
| `stress_test` | A stretch or the whole outline | Up to 12 findings | Nothing; findings lead to a hole or to another tool |
| `arrange` | Whole outline, when unplaced nodes exist | 1–3 orderings | Positions for unplaced nodes, plus the gaps as `open` nodes |

An empty outline offers exactly two starts: "paste an outline" and "add the first node". `guide` joins them when it is built. Cutting pasted text into nodes is itself an adoption, so **until F9 "paste an outline" is not offered as a start**: it would be a billed run whose result cannot be written yet. Before F9 the empty outline offers "add the first node" alone, and `import_outline` does not appear among the tools; section 13 keeps that interval short.

## 6. The shell

### 6.1 Code layout

```
web/
  src/
    api/          generated types, the client, error type, query keys
    shell/        app frame, router, session, navigation registry, error boundary, toasts
    shared/       components used by more than one feature (dialog, picker, text field with counter…)
    features/
      outline/ assist/ cards/ ideas/ project-settings/ transfer/ keys/ usage/ account/ setup/
    locales/      en/*.json, zh-CN/*.json   (one namespace file per feature, plus common and errors)
    styles/       design tokens (CSS custom properties) and base styles
```

A feature may import from `api`, `shell` and `shared`, never from another feature, except that `outline` and `assist` share one module boundary (`assist` renders inside the outline screen). ESLint enforces the import rule.

### 6.2 Dependencies

The stack in `AGENTS.md` stays. Within it the shell fixes these libraries, so screens do not each choose their own:

| Need | Choice |
| --- | --- |
| Routing | React Router |
| Server state, caching, polling | TanStack Query |
| Typed HTTP | `openapi-typescript` (build time) and `openapi-fetch` |
| Translations | i18next, react-i18next |
| Accessible primitives | Radix for dialogs. Shared action menus use the native popover top layer and provide keyboard navigation. |
| Tests | Vitest, Testing Library, MSW, `vitest-axe`; Playwright for the smoke test |

No global state library: server state lives in the query cache, the rest in the URL and in component state. No CSS framework is fixed here; styles are plain CSS over design tokens, so the chosen visual direction is a token set and a component skin, not a rewrite. Adding any other runtime dependency needs a line in the task file.

### 6.3 Session

- The session is the existing HttpOnly cookie. The client never sees or stores a token. All calls go to the relative path `/api/…` with credentials included; there is no configurable API base URL in the built app.
- On load: `GET /api/meta` (G2), then `GET /api/auth/me`. `401` → `/login` (or `/setup` when setup is required). `must_change_password` → `/password`, and nothing else is reachable.
- Any later `401 auth.authentication_required` clears the query cache and goes to `/login`, remembering the path. Unsaved drafts stay in the draft store and are offered again after sign-in.
- `403 auth.password_change_required` → `/password`. `403 auth.origin_not_allowed` → a full-page message that the app was opened at an address the server does not accept, with the right address from `meta.public_url` as a link. This is the error a local user gets by typing `localhost` instead of `127.0.0.1`, so it must be explained and not shown as a failed save.
- A failed sign-in always shows the same message (the server does not say why). After repeated failures the screen adds that the account may be locked for fifteen minutes and that restarting the program clears the lock.
- **Sign-out never deletes unsaved text.** It first tries to save every draft of this user. If all are saved, it signs out. If any cannot be saved, it lists them by title and asks: go back and deal with them, or sign out and keep them on this computer for the next sign-in. There is no "discard all" in this dialog; a draft is discarded only from its own editor.

### 6.4 API client and types

- `server` exports its OpenAPI document with a command (`python -m app.cli openapi`, G5a), written to `web/src/api/openapi.json` and **committed**. `pnpm gen:api` turns it into `web/src/api/schema.d.ts`, also committed.
- The web CI job regenerates the document and the types, then checks both files for changes. A backend PR that changes the API therefore shows the change in a reviewable file, and the frontend build breaks where it is affected.
- All calls go through one `api` object built on those types. Screens never call `fetch`.
- Several routes return untyped objects today (entities, usage, playground, and the `content` of assist items). G5a gives them response models and publishes the per-tool item schemas. Until then the client declares the few missing types by hand in one file, `api/untyped.ts`, which G5a deletes.
- The client adds `Accept-Language` from the interface language (it matters before sign-in; afterwards the server uses the account's locale).
- Lists are paged with `offset` and `limit` (at most 100). The client loads pages on demand; it does not fetch "everything" in a loop except where a screen needs the whole set and says so (the card picker searches on the server instead).

### 6.5 Errors

Every non-2xx answer is parsed into one `ApiError {status, code, message, params}`. A response that is not the envelope (a proxy page, a network failure) becomes `code: "network"` or `"unexpected"` with a local message.

- **Behaviour is chosen by `code`, text by `message`.** The server's message is already in the user's language and is shown as it is. The client holds its own text only for what the server cannot say: network failure; the field-level `type` values in `validation_failed` (`params.errors[{field, type}]`); and the provider causes inside `ai.all_credentials_failed` (`params.errors`), which are class names. These are mapped in `locales/*/errors.json` with a general fallback.
- Show field errors on the field, a failed save beside the control with the draft kept, and a failed load in its region with retry. Unexpected errors use the same placement. Use a notice when it is the only feedback and the error boundary for render failures. A `404` on a project or node shows "not found" in place and a way back; it is also what another user's record answers, and the client treats the two alike.
- Codes with their own handling: the three `auth.*` codes above, `revision_conflict` (6.7), `assist.outline_changed`, `assist.anchor_changed`, `assist.already_adopted`, `assist.not_adoptable`, `assist.adoption_edited`, `assist.too_many_runs` (the start button explains that two runs are already going), `ai.no_credential_for_tier` and `ai.no_usable_credentials` (a link to the keys screen), `ai.all_credentials_failed` (4.5), `import.too_large`, `import.unsupported_version`.
- Model calls skip unreadable keys. If no key is usable, `ai.no_usable_credentials` reports their count in `params.unreadable`. The keys screen identifies them by their `unreadable` flag.
- Nothing the author wrote is put into an error report, a console log or an analytics call. There is no telemetry.

### 6.6 Locales

- Interface language: the account's `locale`; before sign-in the browser's language, where any `zh*` maps to `zh-CN`. Changing it in the account screen saves with `PATCH /api/me` and switches at once.
- The document's `lang` follows the interface language. Regions holding the author's text carry the project's writing language as their own `lang`, so fonts, line breaking and screen readers treat Chinese content correctly under an English interface and the reverse.
- No string in a component. Keys exist in both `en` and `zh-CN`; a test compares the key sets of every namespace and fails on a difference or an unused key. Codes from the API (genres, target forms, states, tools, checks, providers, statuses, severities) are translated on the client under `common:codes.*`; a test fails when a code in the generated types has no translation.
- Dates and numbers through `Intl` in the interface language. Times are shown in the browser's zone; the usage month is a UTC month and is labelled so.
- Chinese text is written for this reader: plain words, no English jargon where a Chinese word exists. The term list is section 12.3.

### 6.7 Unsaved and conflicting edits

**Saving.** A text field keeps a local draft from the first keystroke. The draft is saved when the author leaves the field, presses Ctrl+S, or stops typing for a few seconds; state, pin and card changes save at once. A save state is always visible near the field: saved, saving, not saved (with the reason and a retry).

**The draft store.** Unsaved drafts are kept in the browser's `localStorage` so that a reload, a crash or an expired session does not lose text.

- **Key:** user id, resource, the revision the draft was based on, and an id of the tab that wrote it. Two tabs editing the same node therefore keep two drafts and neither overwrites the other. A tab's id lives in `sessionStorage`, so it survives a reload of that tab. Duplicating a tab copies `sessionStorage`, so two tabs could start with the same id; each tab announces its id to the others when it opens and takes a new one if another tab already holds it.
- **Lifetime:** a draft is removed only when it has been saved, or when the author discards it in its editor. Nothing else removes drafts: not sign-out (6.3), not an expired session, not an upgrade.
- **Reopening:** on opening a resource the editor looks for drafts of it from any tab. One of its own is shown as unsaved work, never as the saved content. A draft left by another or a closed tab is offered: "unsaved text from an earlier window" — open it, or leave it.
- **A failed write** (storage full or switched off) is shown at once as "not saved, and could not be kept on this computer", with the text still in the field and a copy button. The editor then blocks navigation away until the author saves or chooses to leave.
- Leaving the page with a save in flight or a draft that could not be stored triggers the browser's leave warning.

What the author should know about drafts, stated once in the account screen: they are kept unencrypted in this browser's profile on this computer; they stay there after the session ends, until saved or discarded; and they are tied to the address the program is opened at, so they are not shown if the port or the address changes (which is why the launcher does not change the port on its own, 9.5).

**Revisions.** Cards already require `revision` on change. Outline `PATCH`, move and delete will require it too and answer `409 revision_conflict` with `current_revision` (a separate PR; F6 assumes it). The client sends the revision it loaded.

**On `revision_conflict`** the client reloads the resource and opens one dialog showing the author's text and the current text side by side, field by field: keep mine (save again on the new revision), keep the other (the draft is discarded by this choice), or copy mine to the clipboard and keep the other. Nothing is merged automatically, inside a field or between fields. If the resource was deleted (`404`), the draft is offered as a new unplaced node or a copy to the clipboard.

A move or delete that conflicts reloads the tree and asks again; it is never retried automatically.

With one author, conflicts come from a second tab and from adoption landing while a node is being edited. After any adoption, undo, move or bulk create the client refetches the tree; open editors keep their drafts and meet the same dialog when they save.

**No revision exists** for ideas, rules and the settings document; the last write wins. Acceptable for one author; listed as a follow-up, to be closed before organisations.

### 6.8 Runs

One poller for every run:

- Starting a run returns `202`; the run appears at once in the help region as queued.
- While `queued` or `running`: `GET …/runs/{id}` every 1.5 s for the first 30 s, then every 4 s. Polling stops while the tab is hidden and resumes with an immediate fetch.
- On load, the client lists runs with status `queued` and `running` and attaches the poller, so a reload or a second tab picks up runs in progress. The global header shows that a run is going, on every screen, and takes the author to it.
- Terminal states are shown in words: succeeded; succeeded in part (`partial`, some items could not be read); failed, with the reason; cancelled; interrupted ("the program restarted; run it again"). A run carries only `error_code` today; G12 adds the translated message, and until it exists the client shows the code's text from its own `errors.json`. There is no automatic re-run, because a re-run is a billed call.
- Cancel is always available while a run is active. The author can keep working during a run; nothing is locked.
- The poller is behind one hook. Progress over SSE can replace the polling later without touching screens.

### 6.9 Loading and empty states

- A region that is loading keeps its frame and shows a placeholder of the right shape; the whole page never blanks after the first load. Data already in the cache is shown while it is refreshed.
- An empty state says what the thing is for in one sentence and offers the one or two actions that make sense: an empty project list offers "new project" and "import a project file"; an empty outline, section 5; no keys, a link to the keys screen from wherever a tool would be started.
- A tool cannot run without a usable key for its tier. With G14 the start control knows this before the author types a long note and says so, with a link to the keys screen. Until G14 the server's error after pressing start says it, and the note the author typed is kept.

## 7. Backend gaps and the smallest answer to each

Each is a backend task. None changes a hard rule; three needed a line in `AGENTS.md`, amended with this design (section 15).

| # | Gap | Smallest answer | Review |
| --- | --- | --- | --- |
| G1 | The server does not serve the web app. | Serve the built files (`INKSTAGE_WEB_DIR`) as a **static mount**, not as a route: a route would run the global request dependency and lock the app out for an account that must change its password. Missing files under `/assets/` answer `404` so older pages can detect assets removed by an upgrade. Other non-file paths answer `index.html`. Unknown `/api/*` paths keep the JSON `404` envelope. Hashed assets are cached for long, `index.html` never. Security headers on these responses: a content security policy allowing only same-origin scripts, styles, images and connections, `frame-ancestors 'none'`, `X-Content-Type-Options`. `/docs` keeps working. | final (exposure) |
| G2 | A browser cannot tell the server's version or whether setup is needed. | `GET /api/meta`, public: `{version, setup_required, public_url, supported_locales, default_locale}`, nothing else. `setup_required` is true only while **no account of any role exists**. The path joins the three that stay reachable while a password change is pending, or it would answer `403` exactly when the shell needs it. | with G3 |
| G3 | The first account is created only from the CLI. | `POST /api/setup` `{token, email, password, display_name, locale}` creates the `admin` through the same service as `create-admin`, with its audit entry, and signs in. Conditions: (1) **no account exists** — the same test as `setup_required`; a database that already holds any account, for example the `user` created by the trial guide, answers `404`; (2) a **setup token** is configured for this start. The launcher creates a random token per start while setup is required, passes it to the server through the environment, and puts it in the address it opens (in the URL fragment, which is not sent to the server or logged). While setup is required the launcher also keeps the token in its lock file, readable by the current user only, so that a second start can reopen setup (9.1 step 4); it removes the token from the file when setup is done or the server stops. With no token configured the route is `404` and the CLI is used; that is the hosted case. The token is compared in constant time **before** any password hashing, is excluded from the settings `repr`, and is never logged. A token from before a restart is refused with its own code, and the setup screen says "this page is from an earlier start; use the window the program just opened". | final (accounts) |
| G4 | "Choosing models" looks like hand-editing `models.yaml` (rule 11). | It does not have to be: a credential's own `tier_models` already names the model for each tier and is tried before the catalogue, and a key with both tiers set works while every catalogue entry is still a placeholder. The keys screen writes that field (both tiers required, 4.5), so no file is edited. What is missing is knowing what to type. Bring forward the backlog item **provider presets**: `server/config/presets.yaml`, read at startup and read-only, served by `GET /api/model-presets` to signed-in users: per preset a name, provider, base URL, suggested fast and strong model ids, and known gaps. A preset's base URL passes the same validation as a typed one. The screen fills the form from a preset and the author can overwrite every field. | final (credentials, outbound URLs) |
| G5a | API types cannot be generated for every route. | Response models for entities, usage and playground; the per-tool item content models published as named schemas in the OpenAPI document; `python -m app.cli openapi` prints the document. | coordinator |
| G5b | The usage summary has no grand total and no key labels. | Add the month's total (`known_cost_usd`, `unknown_cost_calls`, as elsewhere) so the client never adds money, and each credential's label, because revoked credentials are not returned by the credentials list. | final (money) |
| G6 | Cost is unknown for any model without a line in `pricing.yaml`, and a monthly cap ignores calls of unknown cost. | Keep unknown as unknown (rule 7). Prices are **not** put into presets: a stale price shown as a cost is worse than "unknown". The launcher copies the pricing example into the config folder on first start; editing it stays an operator act. For the cap, `GET /api/model-presets` and the credentials list need not change: the keys screen needs one fact per key, whether each of its two models has a price, so the credentials list gains `priced: {text.fast: bool, text.strong: bool}`. A tier is priced only when its model has a price for **both** input and output tokens; an empty price map, as in the shipped example, does not count. With it the screen can say that the limit cannot work (4.5). | with G10 |
| G7 | Outline changes carry no revision. | In progress in another PR (`revision` on PATCH, move, delete; `409 revision_conflict`). | — |
| G8a | A deleted outline node or subtree cannot be restored. | `POST …/outline/nodes/{id}/restore` (the subtree comes back at its old place, or unplaced when the place is gone) and a `deleted=true` filter on the list. Ships with F7. | coordinator |
| G8b | Nothing else deleted can be restored. | Restore for entities (with the place-cycle check from the backlog), ideas, rules and projects, plus list filters. Last. | coordinator, unless it changes scoping |
| G9 | The admin's password is reset only from the CLI (rule 4), and a lockout cannot be cleared. | No web route (the rule stands). The Windows package ships a *Reset password* entry that runs the CLI through the launcher's configuration step (9.1), shows the sign-in email of the account, and asks for the new password in its window. Restarting the program clears a lockout, because the counter is in memory; the sign-in screen says so. | — |
| G10 | A stored key cannot be replaced, so a mistyped key can only be deleted and typed again from nothing, and an `invalid` key cannot be tested again. | `PATCH /api/me/credentials/{id}` accepts `key`: it re-encrypts, updates the masked ending, and sets `invalid` back to `active`. `base_url` stays unchangeable. | final (credentials) |
| G11 | One key that cannot be decrypted stops every call: `credentials.unreadable` is raised inside the router's loop, so a tier call answers `500` even when another key works. The list does not show which keys are unreadable. | The router treats an unreadable key as unavailable (a fourth reason beside `disabled`, `invalid`, `over_cap`) and goes on to the next; when no key is left, `ai.no_usable_credentials` counts it. The credentials list gains `unreadable: bool`. Replacing the key (G10) or deleting it clears the state. | final (model layer) |
| G12 | A failed run has a code but no message. | `RunOutput` gains `error_message`, translated like any error at read time. | coordinator |
| G13 | The run list has neither cost nor the anchor's title. | Add the three cost fields of the run detail and `anchor_title` (the node's current title, or null when it is gone) to list entries. | final (money) — may be merged with G5b |
| G14 | The client cannot know, before a run, which tools fit an anchor, which tier a tool uses, or whether the user has a usable key for it. | `GET /api/assist/tools`, for signed-in users: per tool its anchors, its tier, and `ready` (whether the router would find at least one usable pair for this user now). No model ids in the answer. | coordinator |
| G15 | Provider calls ignore the system proxy (`trust_env` is off), and a proxy that answers DNS with reserved addresses makes a valid base URL fail as `credentials.invalid_base_url`. | The backlog item "Outbound proxy": one explicit setting, written by the launcher from `launch.toml`. Needed before F4 **only if** the owner reaches the providers through a proxy (section 15). | final (model layer) |

**Outbound proxy (B10).** The author can choose a trusted proxy program to reach otherwise inaccessible model providers. On Windows, open **设置模型代理 (Set model proxy)** and restart Inkstage after saving. The launcher reads `outbound_proxy` from `launch.toml`, and `INKSTAGE_OUTBOUND_PROXY` takes precedence for an operator who sets it explicitly. All provider requests use that proxy when set, including key tests. System proxy variables stay disabled, and a proxy failure cannot trigger a direct connection.

Compatible endpoint URLs still require HTTPS and reject private or reserved IP literals and known loopback hostnames in proxy mode. The proxy resolves the provider hostname and opens the upstream connection. Inkstage cannot check that resolved address or pin the connection to it, so direct mode's checks against DNS rebinding and private DNS results do not apply. The author opts into that trade-off by choosing the proxy. Keep TLS verification and use a proxy you trust to enforce the intended upstream address policy. [HTTPX tunnelling](https://www.python-httpx.org/advanced/proxies/#forward-vs-tunnel)

Checked and found sufficient: export and import, the outline tree in one request, run listing by status for the poller, item notes and states, adoption including cards, credential masking and revocation, the error envelope, locale handling.

## 8. First-run setup

**Amended 2026-12-14.** Task P2 of `personal-edition.md` removes step 1 (the account), replaces `/login` with the start-password screen, and changes how the launcher opens the browser (a one-time token for a session, in place of the setup token for an account). Sections 3, 6 and 9 of this document change with it. Until P2 is merged, this section describes what is built.

Enter account setup automatically while `meta.setup_required` is true. After account creation, offer step 2 again while there is no key and step 3 again while there is no project, including after a restart. Both remaining steps can be skipped. A resumed flow never creates the account again.

1. **Account.** Interface language (Chinese preselected from the browser), email, display name, password twice (at least 10 characters). The screen explains that the email is only a sign-in name on this machine and that nothing is sent anywhere. Sends `POST /api/setup`.
2. **A model key.** The form and behaviour of section 4.5: choose a preset or "other (OpenAI-compatible)", paste the key, confirm the two models, **Save and test**. Each model's result is shown on its own line. A failed test leaves the key saved and marked "did not pass", with **Replace the key** beside it. A note states where the key is stored, that it is encrypted with the master key on this machine, and what a lost master key means (section 9.4).
3. **A first project.** Name and writing language (Chinese preselected), then the outline's empty state. "Import a project file" is offered beside it.

Skipping step 2 is allowed: the outline, cards, ideas and export work without a key. The header then shows "no model key yet" until one is added.

**Work that already exists elsewhere.** A database from a source checkout (for example the trial in `server/README.md`) is a different home folder with its own account, and the package does not look for it. The way across is the one the product already has: export each project there as a project file, and import it here. Model keys are entered again; usage history stays behind. The setup's last step and the Chinese user guide say this in two sentences. If the launcher is pointed at an existing database instead, setup is not offered, because an account exists, and the author signs in with it.

What still needs a terminal or a file, by design: resetting the admin password (G9, a window that asks one question); editing prices (G6). Neither is on the path of ordinary use.

## 9. One-command start

### 9.1 The launcher

One entry point, `python -m app.launch <command>`, in the server package. The packages wrap it so they share the same behavior. The `start`, `backup`, `restore`, `reset-password` and `cli …` commands share a configuration step so they open the same database:

1. Resolve the **home folder** (9.2) and create it on first start.
2. Resolve the master key for commands that use it (9.4). Database backup and restore can run when the key is unreadable. Including the key in a backup requires a valid key.
3. Build the settings: data directory, master keys, public URL, and from the public URL the allowed origin and whether cookies are `Secure` (9.5). Values already present in the environment win, so an operator can override anything.

`start` then continues:

4. **Already running?** If this home folder's server answers on its address (the launcher keeps a lock file with the process id and address, and checks `GET /api/meta`), open the browser there and exit. While setup is still required, the address it opens is `/setup#token=…`, with the token read from the lock file (G3): an author who closed the tab before creating the account and double-clicks *Start* again lands on a setup page that works, not on one that tells them to use a window they no longer have. A second double-click is therefore harmless at every stage. If the port is held by something else, see 9.5.
5. Back up the database when a migration is pending or the newest backup is more than a day old (9.6), then migrate. If the database is **ahead** of the code (an older program started on newer data), stop with a message saying so; never run.
6. Start the server (single process) and wait for `GET /api/health`.
7. Open the browser at the public URL — at `/setup#token=…` while setup is required — unless told not to (`--no-browser`, and always in Docker).
8. On stop (window closed, Ctrl+C, container stop) shut down cleanly so running runs are recorded as interrupted. On Windows this needs a handler for the console's close event.

Everything the launcher says to a local user is one plain sentence per event, in Simplified Chinese when the operating system's language is Chinese, else English, from the launcher's own two-language message file: port in use, data folder not writable, database newer than the program, a new master key was created, backup written. `AGENTS.md` rule 8 allows exactly this exception and no other CLI output.

### 9.2 Where things live

| | Windows package | Docker | From source |
| --- | --- | --- | --- |
| Program | The unpacked folder; replaced on upgrade | The image | The checkout |
| Home folder | `%LOCALAPPDATA%\Inkstage` | Volumes | `../data` as today, unless set |
| Data (`INKSTAGE_DATA_DIR`): database, backups | `<home>\data` | volume `inkstage-data` | `<home>` |
| Config: master key file, optional `models.yaml`, `pricing.yaml`, `presets.yaml`, `launch.toml` | `<home>\config` | volume `inkstage-config` | `server/.env` as today |

- There is still exactly one data directory. The config folder holds no user content.
- **Data never sits inside the program folder**, so replacing the program cannot delete it.
- The default is the per-user application folder, not Documents: Documents is often synchronised by a cloud drive, and a synchronised SQLite database in WAL mode can be corrupted. *Back up* (9.6) is what goes to Documents or a USB stick, and the start window and the account screen both say where the data is and how to back it up.
- `launch.toml` holds the few local settings: port, data directory, public URL, proxy. The launcher writes it itself when it asks the user a question (9.5); nobody has to edit it by hand.

### 9.3 Packaging

**The web app** is built once (`pnpm build`) and its output is copied into each package; the server serves it (G1). Server and web are always released together under one version, shown in the interface from `meta.version`.

**Windows, first.** A zip built by CI on a Windows runner includes an embedded Python with the locked dependencies, the server, the built web app and four launcher entries: *Start Inkstage*, *Back up*, *Restore Inkstage* and *Reset password*. Unpack anywhere and double-click *Start*. Start works offline without another installation or administrator rights. The window shows the address, where the data is and how to stop the server.

Acceptance tests for the task, on a clean Windows 11 account, offline:
- from unzip to the setup screen with one double-click;
- a second double-click while running opens the browser and starts nothing;
- clicking inside the window does not freeze the program (the launcher turns off the console's quick-edit selection, which otherwise pauses output and with it the server);
- closing the window stops the server cleanly, and runs in progress are recorded as interrupted.

Known rough edges, stated in the release notes rather than hidden: Windows may warn about files from an unsigned download (no code signing for now, section 15); the first start may trigger a firewall prompt, which can be declined because the server listens on this machine only.

**Docker, after it.** One image built in two stages (web build, then server with the built files); the entrypoint is the launcher; `docker compose up` is the one command; the compose file publishes the port on `127.0.0.1` only, mounts the two volumes and passes `INKSTAGE_PUBLIC_URL`. Other commands run as `docker compose exec inkstage python -m app.launch cli …`, so they pass through the same configuration step. A second compose file for hosting (reverse proxy with TLS and a per-address rate limit on `/api/auth/login`) is the deployment task's, not this design's.

### 9.4 The master key

- Created by the launcher with the same generator as `generate-master-key`, written to `<config>\master.key`, readable by the current user only, and passed to the server as `INKSTAGE_MASTER_KEYS` (the rule that keys come from the environment is unchanged; the launcher is what sets the environment). It is never shown in the browser and never sent through the API.
- It sits in the config folder, **not** in the data folder, so that copying or sharing the data folder does not hand over the key with it.

**The launcher's three cases, at every start:**

| Key file | What the launcher does |
| --- | --- |
| Present and valid | Uses it. |
| **Absent** (first start, or lost) | Creates a new one and starts. If a database already existed, it says so in one sentence: "the key file was missing; a new one was created. Your projects are unaffected. Model keys saved earlier can no longer be read — add them again in *Model keys*." |
| Present but **not usable** (cannot be read, or not a valid key) | Stops, names the file, and changes nothing. It never overwrites or replaces a key file that exists, because the file may be the only copy and the fault may be temporary (permissions, a disk error). The message gives the two ways forward: fix access to the file, or move it aside and start again, which leads to the row above. |

When the author copies a readable, valid key back into a home they control, the launcher restricts the copied file to their account before using it. If it cannot restrict the copy safely, it keeps the file and tells the author to recover the key from a copy they can read.

**A lost key never keeps the author from their work.** Projects, outlines, cards, ideas and usage records are not encrypted with it. What is lost is the stored model keys. After a start with a new key file:
- the keys screen marks each old key "can no longer be read" and offers replace or delete (4.5, G11);
- the router skips unreadable keys (G11), so a newly added key works at once, without the old ones having to be removed first;
- the header shows "a model key needs attention" until none is unreadable.

Both halves of G11 are required for this section's promise. Until G11 is merged the promise is not true — one unreadable key answers `500` for every tool — so B8 (the package) depends on it.

- **Backing the key up** is optional for a local author. *Back up* (9.6) does not include it by default; a switch includes it for people moving to another machine, with the warning that the backup then opens the stored keys.
- The interface and the docs never suggest that keys are safe from someone who has both the key file and the database (rule 6).
- Rotation stays a CLI operation as documented in `server/README.md`.

### 9.5 Address, origin, cookies

- One new setting, `INKSTAGE_PUBLIC_URL`: the address users type. Default for the launcher: `http://127.0.0.1:47600`. Port 8000 is avoided because development tools commonly take it.
- From it the launcher derives `INKSTAGE_ALLOWED_ORIGINS` (exactly that origin) and `INKSTAGE_COOKIE_SECURE` (true when the scheme is `https`). This closes the backlog note "Allowed origins". Explicit values still win.
- The server listens on `127.0.0.1` unless told otherwise. Listening on other interfaces is an explicit setting and the launcher prints a warning naming what must be in front of it (TLS, rate limit) — the items already on the deployment checklist.
- **If the port is held by another program** the launcher does not pick another silently, because the address would change and with it the allowed origin and the drafts the browser shows (6.7). It asks in its window: "port 47600 is in use by another program. Use 47601 from now on?" On yes it writes the port to `launch.toml` and uses it at every later start, so the address changes once, knowingly, and not from day to day.
- The web app is served from the same origin as the API. There is no CORS, and the existing `SameSite=Lax`, HttpOnly cookie and the origin check on writes are the whole cross-site defence; the content security policy of G1 is the defence against injected script.
- `localhost` and `127.0.0.1` are different origins. The launcher always opens the configured one, and the interface explains the mismatch when it meets it (6.3).

**Nothing here blocks hosting.** A hosted server sets `INKSTAGE_PUBLIC_URL=https://…`, runs behind a proxy, uses PostgreSQL through `INKSTAGE_DATABASE_URL`, takes its master key from its secret store instead of a file, and configures no setup token. The web app has no address built in. What hosting still needs is already listed elsewhere and unchanged: the login rate limit and lockout redesign, the admin console API, API tokens.

**Development.** Develop screens against the built app served by FastAPI so the API and the frontend share an origin. `pnpm dev` starts Vite for frontend tooling without an API proxy.

### 9.6 Backup, upgrade, migration

- **Automatic copies.** At start the launcher writes a consistent copy of the SQLite database through the SQLite backup API to `<data>\backups\` when a migration is pending **or** the newest daily copy is more than a day old. Each has a time and schema revision in its name. A pre-migration copy starts with `inkstage-upgrade-`. After a successful start, keep the newest three verified pre-migration copies independently of daily retention. Automatic copies happen only at start, so use **Back up** if Inkstage stays open across several days.
- **Pruning.** An older daily copy can be removed after successful startup when at least seven newer verified daily copies each contain at least as many active projects and use at least as much database space. Empty pages do not count toward the comparison. Retention preserves the newest verified copy with projects, including deleted projects. Before an intentional empty start, mark the newest verified copy with projects for permanent retention, whether it is daily or pre-upgrade. If no copy has projects, keep the newest verified managed copy. Dates in the future do not count toward daily freshness or pruning.
- A failed pre-upgrade copy stops startup. If the upgrade itself fails, the launcher names the verified copy it made first. A failed daily copy warns the author and startup can continue.
- ***Back up*** (`python -m app.launch backup --to <folder>`) writes the same kind of copy to a folder the user chooses, while the server is running or stopped. This is the file to keep safe. For PostgreSQL the command refuses and points to `pg_dump`.
- **What a copy contains.** Each backup, including a kept copy or a safety folder, holds the whole database. Model keys deleted later are still there in encrypted form. Erased runs are still there too. Restoring a copy brings both back. Kept copies and safety folders are never pruned. The delete dialogs for keys and runs say this (4.1, 4.5), and the user guide explains how to remove each earlier copy by hand to complete an erasure.
- **Restore Inkstage** runs `python -m app.launch restore`. Close Inkstage before restoring. The window lists verified copies from the automatic backup folder with their date, size and project count and asks the author to choose a number. Use `restore --folder <folder>` to list manually saved copies or `restore --from <copy>` to select one directly.
- The launcher checks the chosen copy, then preserves the current database and any SQLite `-wal`, `-shm` and rollback journal files in a safety folder before installing the replacement. It records enough on disk for another restore or start to complete an interrupted installation. To go back, close Inkstage and choose the dated pre-restore state in **Restore Inkstage**. Leave its side files together so the launcher can read the set. Keep the master-key file separately.
- If the SQLite database is missing or empty and setup previously completed or earlier copies exist, the launcher shows the database path and lists any available copies. It offers restoration, including a search in another folder, or an empty start after the author types the confirmation word in the Start Inkstage window. Scripts can pass `start --empty`. Inkstage writes a marker beside the key after the first account is committed, or when the upgraded launcher first sees an existing account. The marker is local setup history and is recreated from a restored database with an account. With no marker, accounts, projects or earlier copies, the launcher can repeat an interrupted first start. Neither a key file alone nor an environment-supplied key establishes that data existed.
- Restore continues to accept every older form of copy. The first PR that stores any file outside the database must extend backup, restore and the safety folder in that same PR.
- A database held by another program calls for closing that program and retrying. A database too new for this launcher calls for a newer Inkstage. A damaged file is kept for recovery and the launcher describes the available verified copies.
- **Upgrade, Windows:** unpack the new version, start it. Data and config are in the home folder and are found again. **Upgrade, Docker:** pull, `compose up`. Both run the steps above.
- **Downgrade is not supported.** An older program refuses to start on newer data and directs the author to use the newer program.
- The project file export stays the author's own, content-level way to take work out and bring it back, independent of all of the above.

## 10. Extension points, step 1

`extension-points.md` step 1 is the loader, router mounting, `GET /api/extensions`, `GET /api/features` with the `feature.locked` error, and the isolation registry accepting extension models.

**Decided (coordinator, section 15): the backend half comes later; the shell ships two seams now.**

- **Navigation registry.** Project and account navigation are built from a list of entries `{id, route, label key, order, feature?}` registered by features at start-up. Core screens register themselves this way; the scene workbench will; an extension's screens would.
- **Features hook.** `useFeatures()` answers "is this feature allowed, on trial or locked". In this phase it answers "nothing registered" from a constant and makes **no request**. **Core entries never name a feature** — the frontend half of the promise that nothing in the core is gated — and a test asserts it, mirroring the backend test.

**Amended 2026-12-14.** Step 1 is now due and its frontend half is task E3 of `extension-points.md` section 14. How an extension's screens join the app (a folder that is empty in this repository, compiled in at build time), the condition under which the hook makes its one request, and the changed navigation rule (an entry naming a feature is shown in every state the server reports, `locked` included, and hidden only when the server does not know the feature) are in section 12 of that document, and only there. The paragraph below records why the seams came first.

Why later: nothing in this phase is an extension. Text outputs are core and no closed module exists, so both endpoints would return empty lists and the shell would behave identically. The loader is built with the first thing that needs it (the hosted service, or the first closed module); the hook is then switched to the endpoints and `feature.locked` gets its place in the error handler, with no screen changing.

## 11. Accessibility, keyboard, Chinese text, large outlines

### 11.1 Accessibility

- Target: WCAG 2.2 level AA. Everything works with the keyboard alone and at 200 % zoom; focus is always visible; nothing is conveyed by colour alone (node state has a shape or a word as well); motion respects the reduced-motion setting.
- The tree follows the ARIA tree pattern (roving focus, level, position, expanded state announced). Dialogs trap and return focus. Run status changes and save results are announced through a polite live region.
- Component tests run an automated accessibility check; the review of each screen PR includes one pass with the keyboard only.

### 11.2 Keyboard

Everything is reachable with Tab, the arrow keys and Enter, as the tree and dialog patterns require. Beyond that the first version has shortcuts only for the three things done all day:

| Action | Key |
| --- | --- |
| Move through the tree; open and close a level | arrow keys |
| Edit the selected node | Enter (F2 for the title) |
| Add a sibling after; add a child | Ctrl+Enter; Ctrl+Shift+Enter |
| Move the node up or down; in or out a level | Alt+↑ / Alt+↓; Alt+→ / Alt+← |
| Save now; leave an editor | Ctrl+S; Esc |

More shortcuts are added when the owner asks for them (section 16).

**Input methods.** No shortcut and no Enter-to-submit fires while an input method is composing text (`isComposing`). Single-letter shortcuts are not used, so typing pinyin can never trigger an action. This is tested.

### 11.3 Long Chinese text

- Text regions for the author's writing use a comfortable measure (about 32 to 40 Chinese characters a line), generous line height, system CJK fonts (no web font download, so it works offline and loads at once), strict line breaking so punctuation does not start a line, and no italics for Chinese.
- Length counters count what the server counts: Unicode code points, not UTF-16 units. A counter appears as the limit comes near (title 200, body 4 000, purpose 1 000, rule 500, note 500).
- Text areas grow with their content; a 4 000-character body is edited in focus mode without a scroll box inside a scroll box.
- Pasting keeps line breaks and removes control characters the server would refuse, with a note when something was removed.
- Text the model produced is rendered as plain text. Nothing from the API is inserted as HTML.

### 11.4 Large outlines

- The tree is fetched once without bodies (`GET /nodes`). Bodies and purposes are loaded per node when selected and kept in the cache.
- No performance figure is promised in the first version. The tree component takes its rows as a flat list of the visible nodes, so windowing can be added behind it without changing callers when a real outline shows the need.
- Which levels are open, the selection and the scroll position are remembered per project in the browser.
- A move updates the tree at once and is rolled back with a message if the server refuses. After every move, bulk create, adoption or undo the tree is refetched, since renumbering can touch many rows.
- Filter by title, state and pin on the client. Searching inside bodies needs a server endpoint and is a follow-up.
- Nodes are moved with the keyboard and with "move to…" in the node's menu. A move deeper than four levels or into a node's own subtree is refused before the request. Drag and drop is later.

## 12. Testing

### 12.1 What runs

| Level | Tool | Covers |
| --- | --- | --- |
| Unit and component | Vitest, Testing Library | Every feature: rendering from typed fixtures, forms, the error handler, the draft store, the conflict dialog, the poller with fake timers |
| API contract | MSW handlers typed from the generated schema | A handler that drifts from the API stops compiling |
| Static | TypeScript strict, ESLint (including the import-boundary rule), Prettier | |
| Locales | A Vitest suite | Same keys in `en` and `zh-CN`; no unused or missing key; every API code translated |
| Accessibility | `vitest-axe` in component tests | Each screen's main states |
| Smoke | Playwright against the real server on SQLite, with the built app served by it | Starts in F2a with sign-in and sign-out, and grows with each screen: setup with the token, forced password change, create a project, add and move nodes, edit with a conflict from a second page, export |

No test calls a model provider. Flows that need model output (runs, results, adoption, undo, the key test) are tested with scripted API responses in MSW; the server side of those flows is covered by the backend suite with the fake adapter. If a later task wants them in the smoke test, it adds a test-only way to start the server with the fake adapter, never a real key.

Fixtures are short invented samples. CI gains one web job (install, lint, type check, test, build, generated-file checks) and the smoke job.

### 12.2 What must be tested, and where

- **F2a (shell):** 401 at load and mid-session; forced password change locks every other route while `meta` still answers; origin mismatch page; error envelope and non-envelope answers; validation errors land on fields; no core navigation entry names a feature.
- **F6 (draft store and conflict dialog):** a draft survives a reload and a re-sign-in; two tabs on one node keep two drafts; a failed storage write is shown as not saved and blocks leaving; **sign-out with an unsavable draft asks and deletes nothing**; a draft is removed only by a save or an explicit discard; the conflict dialog never merges.
- **F8 (poller):** start, slow-down, hidden tab, every terminal state, pickup after reload.
- **F4 (keys):** save-then-test order; separate results for the two models; the mapping of `params.errors`; `ai.invalid_request` on one model shows the "request not accepted, check the model name" sentence on that model's line, leaves the key usable and still tests the other model; a rejected key on the first call means the second call is **not made** and its line reads "not tested"; an `invalid` key offers replace and not test; unreadable keys are marked; the cap warning appears when a model has no price and when `cap_unreliable` is true.
- **F9 (adoption):** no adopt control without an undo endpoint in the API types; the not-adoptable cases show no control; `assist.adoption_edited` leads to the keep-edited question and never to removal.

### 12.3 Terms (Chinese interface)

The working default. Where the Markdown export already had a word (`server/app/locales/zh-CN.json`), that word is used here, so the screen and an exported file read the same. The owner changes any of them when they see them on screen; they live in the locale files.

| English | 中文 |
| --- | --- |
| outline / node | 脉络 / 节点 |
| fixed / rough / open | 已定 / 草拟 / 空缺 |
| pinned | 已钉选 |
| unplaced | 未安放 |
| body / purpose | 正文 / 用意 |
| card | 卡片（人物、地点、势力、物品、设定） |
| idea pool / idea | 点子池 / 点子 |
| help tools | 求助 |
| option / finding | 方案 / 问题 |
| adopt / undo | 采纳 / 撤销 |
| run | 一次求助 |
| model key | 模型密钥 |
| fast tier / strong tier | 快档 / 强档 |
| usage, cost unknown | 用量，费用未知 |
| bundle | 项目包 |

Tool names: 导入大纲 `import_outline`、自由提问 `free_question`、接续 `bridge`、立住 `justify`、细化 `flesh_out`、情感落地 `ground_emotion`、丰富群像 `enrich_cast`、推演检查 `stress_test`、排序 `arrange`.

One word still differs: the export's heading for the outline is 大纲, and the screens use 脉络, the owner's own word in `outline-and-assist.md`. 大纲 is kept for what the author pastes in (导入大纲). The export heading should follow the screens; it is a one-line locale change listed in section 16.

## 13. Build order

One line is one PR. **Review** follows `docs/workflow.md` rule 2: "final" means coordinator review, then architect final review.

**Backend and packaging**

| # | Task | Needs | Review | Status on main |
| --- | --- | --- | --- | --- |
| B0 | Outline `revision` on PATCH, move, delete (G7) | — | as set there | Done ([#50](https://github.com/winkyme24/inkstage/pull/50)) |
| U1, U2 | Adoption record, then undo (`adoption-undo.md` build order steps 1 and 2) | — | **final** (set there) | Done ([#54](https://github.com/winkyme24/inkstage/pull/54), [#60](https://github.com/winkyme24/inkstage/pull/60)) |
| B1 | Typed responses, item schemas, `cli openapi` (G5a); run `error_message` (G12); `GET /api/assist/tools` (G14) | — | coordinator | Done ([#62](https://github.com/winkyme24/inkstage/pull/62)) |
| B2 | Money read models: usage grand total and key labels (G5b); cost and anchor title on the run list (G13) | — | **final** | Done ([#71](https://github.com/winkyme24/inkstage/pull/71)) |
| B3 | Serve the web app as a mount, security headers, `GET /api/meta`, `INKSTAGE_PUBLIC_URL` and the derived origin and cookie settings (G1, G2, 9.5) | — | **final** | Done ([#56](https://github.com/winkyme24/inkstage/pull/56)) |
| B4 | Setup endpoint with the setup token (G3) | B3 | **final** | Done ([#64](https://github.com/winkyme24/inkstage/pull/64)) |
| B5 | Credentials: replace a key (G10), unreadable keys skipped by the router and marked in the list (G11), `priced` in the list (G6): true only with both an input and an output token price, an empty price map counting as none | — | **final** | Done ([#53](https://github.com/winkyme24/inkstage/pull/53)) |
| B6 | Provider presets and `GET /api/model-presets` (G4) | — | **final** | Done ([#59](https://github.com/winkyme24/inkstage/pull/59)) |
| B7 | Launcher: shared configuration step, home folder, master key cases, already-running check that reopens setup with its token from the lock file, port question, daily and pre-migration copies with pruning, `backup`, `reset-password`, two-language messages (9.1, 9.4–9.6) | B3, B4 | **final** | Done ([#67](https://github.com/winkyme24/inkstage/pull/67)) |
| B8 | Windows package built in CI, with the four acceptance tests of 9.3 | B7, B5, F1, F3 | **final** | Done ([#91](https://github.com/winkyme24/inkstage/pull/91)) |
| B9 | Restore a deleted outline node or subtree (G8a) | B0 | coordinator | Done ([#66](https://github.com/winkyme24/inkstage/pull/66)) |
| B10 | Outbound proxy (G15) — only if the owner needs one; then before F4 | — | **final** | Open ([#113](https://github.com/winkyme24/inkstage/pull/113)) |
| B11 | Docker image and local compose file | B7, B8 merged first | **final** | Open |
| B12 | Restore for cards, ideas, rules, projects (G8b) | — | coordinator | Done ([#69](https://github.com/winkyme24/inkstage/pull/69)) |

**Frontend**

| # | Task | Needs | Review | Status on main |
| --- | --- | --- | --- | --- |
| F1 | Web skeleton: Vite, TypeScript strict, ESLint and Prettier, Vitest, i18next with both locales and the parity test, a neutral design-tokens file, generated API types with the CI drift checks, web CI job | — (starts with `api/untyped.ts`; B1 removes it) | **final** | Done ([#55](https://github.com/winkyme24/inkstage/pull/55)) |
| F2a | Shell core: API client and error handler, session and route guards, sign-in, password change, app frame with the navigation registry and the features seam, loading / empty / error components, the first smoke test | F1 | **final** | Done ([#61](https://github.com/winkyme24/inkstage/pull/61)) |
| F2b | Account screen with language switch; project list with create, rename, delete and project-file import | F2a | coordinator | Done ([#90](https://github.com/winkyme24/inkstage/pull/90)) |
| F2c | The skin: token set and component styles from the chosen visual direction | F2a; the owner's choice (section 14) | coordinator | Done ([#68](https://github.com/winkyme24/inkstage/pull/68)) |
| F2d | Shared screen patterns for the remaining pages ([Task 036](../tasks/036-web-patterns.md)) | F2a, F2c | coordinator | Done ([#72](https://github.com/winkyme24/inkstage/pull/72)) |
| F4 | Model keys: form with presets, save and test, replace, unreadable keys, cap warnings | F2a, B5 (B6 for presets) | coordinator | Done ([#78](https://github.com/winkyme24/inkstage/pull/78)) |
| F3 | Setup screens: account, key (the F4 form), first project | F2a, F4, B3, B4 | coordinator | Done ([#95](https://github.com/winkyme24/inkstage/pull/95)) |
| F5 | Usage | F2a, B2 | coordinator | Done ([#79](https://github.com/winkyme24/inkstage/pull/79)) |
| F6 | Outline I: tree (keyboard, ARIA), unplaced list, node region with editing; **the draft store and the conflict dialog**; a duplicated tab gets a new tab id | F2a, B0 | coordinator | Done ([#87](https://github.com/winkyme24/inkstage/pull/87)) |
| F7 | Outline II: create, move, delete **with restore**, stretch selection, filter | F6, B9 | coordinator | Done ([#92](https://github.com/winkyme24/inkstage/pull/92)) |
| F8 | Help I: start a tool from an anchor, **the run poller**, run status and history, reading results of every existing tool (options with the D3 fields, answers, findings, orderings), item state and note, send to idea pool. `import_outline` is not offered as a start until F9 | F6, B1 | coordinator | Done ([#100](https://github.com/winkyme24/inkstage/pull/100)) |
| F9 | Help II: adoption with editing, the adoption list and **undo**; "paste an outline" appears as a start; for `import_outline`, `free_question`, `bridge`, `justify`, `flesh_out`, `ground_emotion`; the changed-outline, changed-anchor and not-adoptable paths | F8, **U2 merged** | coordinator | Done ([#108](https://github.com/winkyme24/inkstage/pull/108)) |
| F10 | Help III: `enrich_cast` figures adopted with their cards; `stress_test` findings and what follows from them | F9, F7 | coordinator | Open ([#112](https://github.com/winkyme24/inkstage/pull/112)) |
| F11 | Help IV: `arrange` preview, adoption and undo | F9 | coordinator | Open ([#110](https://github.com/winkyme24/inkstage/pull/110)) |
| F12 | Cards: list, search, editor per kind, history and restore | F2a | coordinator | Done ([#103](https://github.com/winkyme24/inkstage/pull/103)) |
| F13 | Idea pool, quick capture, idea to node | F2a | coordinator | Done ([#89](https://github.com/winkyme24/inkstage/pull/89)) |
| F14 | Project settings and rules | F2a | coordinator | Done ([#93](https://github.com/winkyme24/inkstage/pull/93)) |
| F15 | Export and the transfer screen | F2a | coordinator | Done ([#81](https://github.com/winkyme24/inkstage/pull/81)) |
| F16 | Trash view for cards, ideas, rules, projects | B12 and the screens it covers | coordinator | Done (in [#89](https://github.com/winkyme24/inkstage/pull/89), [#90](https://github.com/winkyme24/inkstage/pull/90), [#93](https://github.com/winkyme24/inkstage/pull/93), [#103](https://github.com/winkyme24/inkstage/pull/103)) |
| F17 | Accessibility pass over all screens; Chinese user guide for start, backup, upgrade and moving work between machines | all above | coordinator | Open |

**What can start together.** B0, U1, B1, B2, B3, B5, B6 and F1 have no dependency on one another. B4 follows B3; B7 follows B3 and B4. After F2a: F2b, F4, F5, F6, F12, F13, F14 and F15 are independent of one another. The outline chain is the critical path: F6 → F7, and F6 → F8 → F9 → F10 / F11; F7 and F8 run side by side.

**Visual direction.** F2c sets the visual roles. F2d supplies the [shared patterns](visual-screens.md#一共用组件) so feature tasks can implement their own screens without separate dialog, table or editor patterns.

**First usable point for the owner:** the Windows package (B8) with F2a, F2b, F4, F3, F6, F7 and F8: double-click, create the account, add a key, build an outline by hand, ask every tool and read what it says, send options to the idea pool. **Adoption follows with F9**, as soon as U2 is merged; U1 and U2 start at the same time as everything else so that the interval is short.

Final reviews in total: B2, B3, B4, B5, B6, B7, B8, F1, F2a; then B11; B10 if built; U1 and U2 under their own design.

## 14. Visual brief

**Chosen on 2026-12-13.** The [visual specification](visual.md) records the approved direction. The brief below records the original design exercise.

This section is written to be handed over on its own. Everything a designer needs is inside it.

### 14.1 How this works

1. **Three designers — Claude Opus 5.5, GPT-6.3 Astra and Gemini 4 Neon — each propose one visual direction, working independently**, from this brief alone and without seeing the others' work.
2. **The owner compares the three and chooses.** The chosen direction may take parts from the others ("this one's outline, that one's option view"); putting those parts together is a second, short round with the chosen designer.
3. The result becomes the token set and component skin of task F2c.

**Taste is open.** Mood, colour, type, density, where the regions sit, and whether the result feels like a study, a workshop or something else are yours to propose. What follows fixes only what must be the same so the three can be compared fairly.

### 14.2 Who it is for

A novelist who writes long fiction in Chinese and is not a programmer. They will sit in this interface for hours at a stretch, mostly reading and deciding: reading their own outline, reading what a model proposes, comparing, editing a little, accepting or refusing. It runs in a desktop browser on Windows, on a laptop or a large monitor. It is their private working desk, not a product page.

### 14.3 What to deliver

- **One self-contained HTML file per designer**, with its CSS and any script inside it. **No external requests of any kind:** no web fonts, no CDN, no remote images, no analytics. Use fonts a Windows machine already has for Chinese. The file must look the same opened from disk with the network off.
- File name: `inkstage-mockup-opus.html`, `inkstage-mockup-astra.html`, `inkstage-mockup-neon.html`. Hand the file to the coordinator, who collects the three and shows them to the owner together. They are not committed to the repository until the owner has chosen.
- **Three screens** (14.5), reachable from a simple switcher at the top of the file that is clearly not part of the design.
- All interface text **in Simplified Chinese**, using the words of 14.6 and the sample content of 14.7 exactly, so the owner compares design and not wording.
- Real HTML controls and real text, not pictures of them. Interaction can be minimal (switching screens, opening one option), but hover and keyboard-focus styles must be present.
- A short note at the bottom of the file, in Chinese, at most 200 characters: what you were going for.

### 14.4 Constraints

- Usable at 1366 × 768 and at 1920 × 1080 without horizontal scrolling. Phones are out of scope.
- Body text for reading must be comfortable for long Chinese passages: sensible line length and line height, no italics for Chinese.
- Text contrast meets WCAG AA. The three node states, the pin and the 出人意料 mark must be distinguishable without relying on colour alone.
- Keyboard focus is clearly visible on every control.
- One theme is enough. A second (dark or light) is welcome but will not be compared.
- Nothing borrowed: no logos, illustrations, icons or layouts lifted from an existing product, and no real company or model names. Simple original marks or plain text labels are fine.
- No invented features. Show what the screens below contain; do not add collaboration, chat, AI avatars, word-count goals or dashboards.
- The product name is 墨台 (Inkstage). No slogan is needed.

### 14.5 The three screens

**Screen 1 — 脉络, at rest.** The outline of the sample project with:
- the tree of 14.7: 「第一卷」 collapsed, 「第二卷」 and 「第三卷」 open, every visible node showing its state, and the pins;
- the node 「灯灭之夜」 selected, its 正文 and 用意 readable and visibly editable, its cards listed, and the indication 「已保存」;
- the two 未安放 fragments;
- the project navigation and the account navigation of 14.6;
- one help run in progress somewhere visible: 「推演检查 · 进行中」;
- the stretch from 「灯灭之夜」 to 「旧账本」 is where the author is stuck: the node 「？怎么查到船上」 between them is 空缺.

**Screen 2 — 脉络, choosing a way through.** The same outline after the author asked 「接续」 for the stretch between 「灯灭之夜」 and 「旧账本」:
- it is clear which stretch the help is about;
- the three options of 14.7 can be told apart at a glance (title, 意料之中 or 出人意料, how many nodes, the first reason);
- option B is open in full: its proposed nodes and all six reasons, with its non-empty 「有冲突」 impossible to miss;
- option B is being prepared for adoption: its nodes are editable, one has been edited by the author, and the three actions are present: 「采纳」, 「放进点子池」, 「不要」. Near 「采纳」 the line 「采纳之后可以撤销」;
- the run's cost reads 「已知费用 $0.0412，另有 1 次调用费用未知」;
- the outline is still visible or one obvious step away.

**Screen 3 — 第一次使用：添加模型密钥.** Step 2 of three in first-run setup, **after a test that failed for one of the two models**:
- progress through the three steps (账号 · 模型密钥 · 第一个项目), the first done;
- the form, filled with the sample data of 14.7: service, address, key (masked), 快档 model, 强档 model;
- the key is already saved; the two test results are shown one per line: 「快档 qinghe-swift-2：通过，费用 $0.0001」 and 「强档 qinghe-deep-3：没有通过——服务方没有接受这次请求，请检查模型名是否正确」;
- the note 「密钥加密后保存在这台电脑上。主密钥文件丢失时，只需要把模型密钥重新填一遍，稿子不受影响。」;
- the actions 「保存并测试」 with the hint 「会产生两次很小的计费调用」, 「更换密钥」, 「下一步」 and 「先跳过」.

### 14.6 Words to use

States and marks: 已定 · 草拟 · 空缺 · 已钉选 · 未安放 · 意料之中 · 出人意料 · 已保存

Project navigation: 脉络 · 卡片 · 点子池 · 项目设置 · 导入导出

Account navigation: 模型密钥 · 用量 · 账号

Node fields: 正文 · 用意 · 涉及

Help: 求助 · 接续 · 推演检查 · 方案 · 采纳 · 撤销 · 放进点子池 · 不要

The six reasons, in this order: 站得住，因为 · 用到了 · 一举几得 · 为后面埋下 · 代价 · 有冲突

Card kinds: 人物 · 地点 · 势力 · 物品 · 设定

### 14.7 Sample content (invented; use as written)

Project: **《雾港灯》** — 悬疑，长篇。主题一句话：一座灯塔熄灭的那一夜，港里每个人都少说了一句话。

Cards: 林晚舟（人物，灯塔看守人的女儿）· 老秦（人物，渡船船老大）· 何医生（人物，港上唯一的大夫）· 雾港灯塔（地点）· 潮信会（势力，船户的互助会）· 旧账本（物品）

Outline (state in brackets; ★ = 已钉选):

- 第一卷 归港 〔已定〕
  - 晚舟回到雾港 〔已定〕
  - 父亲的葬礼上没有人提那一夜 〔已定〕
- 第二卷 灯灭 〔草拟〕
  - 灯灭之夜 ★〔已定〕
  - ？怎么查到船上 〔空缺〕
  - 旧账本 ★〔草拟〕
  - 何医生改口 〔草拟〕
- 第三卷 潮信 〔草拟〕
  - 潮信会的规矩 〔草拟〕
  - ？谁先开口 〔空缺〕
  - 灯重新亮起 ★〔草拟〕

未安放: 「老秦在雾里唱的那支船歌」〔草拟〕；「晚舟小时候数过的台阶：一百零七级」〔草拟〕

Selected node 「灯灭之夜」:
- 正文：十一月初九，大雾。灯塔在子时前后熄了约莫一刻钟。那一刻钟里有一条渡船离港，没有登记。第二天清早，看守人被发现倒在塔底，身上没有伤。港里人都说是年纪到了。
- 用意：全书的原点。要让读者和晚舟一样，起初觉得"只是一次意外"，回头看才发现每个人的说法都差了一点。
- 涉及：林晚舟、雾港灯塔、老秦

The stretch asked about: from 「灯灭之夜」 to 「旧账本」. Author's note to the tool: 「晚舟不是查案的人，她得有个不得不上船的理由。」

Option A — **潮水表对不上** 〔意料之中〕, 2 nodes
- 节点：「晚舟整理父亲的潮水记录，发现初九那页被撕过」；「她拿着缺页去问老秦，老秦让她上船自己看水位」
- 站得住，因为：看守人每天记潮水是本分，女儿整理遗物也是本分，不需要她突然变成侦探。
- 用到了：父亲的职责、老秦、渡船。
- 一举几得：给晚舟上船的理由；第一次让老秦和她单独相处。
- 为后面埋下：缺的那一页，可以在「何医生改口」时出现。
- 代价：线索来得太顺，读者可能猜到账本。
- 有冲突：无。

Option B — **替父亲还一笔船钱** 〔出人意料〕, 3 nodes
- 节点：「潮信会的人上门，说看守人还欠着半年的渡资」；「晚舟不信父亲会欠钱，要求看账」；「会里规矩：账只能在船上对，她只好跟船出港」 ← the author has edited this third node to 「会里规矩：账不出船。她只好跟船出港，这是她第一次在夜里离岸」
- 站得住，因为：她上船不是为了查什么，是为了父亲的名声；这个理由在她知道真相之前一直成立。
- 用到了：潮信会、旧账本、老秦的船。
- 一举几得：把账本提前交到她眼前；交代潮信会的规矩；让"欠钱"这个说法本身成为疑点。
- 为后面埋下：「潮信会的规矩」可以直接承接；"账不出船"在第三卷可以反过来用。
- 代价：潮信会必须比现在设定的更有组织，需要补它的卡片。
- 有冲突：第一卷「父亲的葬礼上没有人提那一夜」里写潮信会送了挽幛、礼数周全，和上门讨债的态度需要一个解释。

Option C — **何医生的出诊簿** 〔意料之中〕, 2 nodes
- 节点：「何医生请晚舟帮忙誊抄出诊簿，初九夜里有一条"船上急症"」；「她去问是哪条船，何医生说记不清了」
- 站得住，因为：港上识字的人不多，请她誊抄合情合理。
- 用到了：何医生。
- 一举几得：把何医生提前带进来；给「何医生改口」留出前后对照。
- 为后面埋下：出诊簿上的笔迹。
- 代价：没有把她送上船，到「旧账本」还差一步。
- 有冲突：无。

Screen 3 (an invented service; do not replace it with a real one):
- 服务：青禾云（兼容接口）
- 地址：`https://api.qinghe.example/v1`
- 密钥：`…k7Qd`
- 快档模型：`qinghe-swift-2`
- 强档模型：`qinghe-deep-3`

### 14.8 What the owner will compare

The designers should know how their work will be judged; the owner should use this list when looking at the three files.

1. **坐得住吗？** 盯着这一屏看一个小时，眼睛和心情怎么样。
2. **我在哪？** 一眼能不能看出自己在脉络的哪一段，哪些已定、哪些空缺、哪些已钉选。
3. **卡在哪？** 那个"想不通"的地方够不够显眼，又不吵。
4. **方案好分辨吗？** 三个方案能不能很快看出区别；打开一个之后，"站得住，因为"和"有冲突"读起来顺不顺。
5. **敢点"采纳"吗？** 写进脉络之前，能不能看清楚将要写进去的是什么，改起来方不方便。
6. **正文读着舒服吗？** 长段中文的字号、行距、每行字数。
7. **第一次用会不会慌？** 填密钥那一屏，一个模型没通过的时候，知不知道该怎么办。
8. **像不像我的书桌？** 整体气质是不是自己愿意天天打开的。
9. **小屏幕挤不挤？** 在笔记本上（1366 × 768）还能不能用。

## 15. Decisions

**Decided by the coordinator** (2026-12-13), recorded here so they are not asked again:

1. **Extension points step 1 comes later;** the shell ships the two seams now (section 10).
2. **The Windows package comes first, Docker after it** (9.3).
3. **Local data lives in the per-user application folder** (9.2).
4. **No code signing for now;** the Windows warning is accepted and stated in the release notes.
5. **The Chinese terms of 12.3 are the working default,** aligned with the Markdown export where the two differed.

**Decided by the owner** (2026-12-13):

6. **The visual direction**, recorded in the [visual specification](visual.md).

**Still the owner's:**
7. **Whether the owner reaches model providers through a proxy.** If yes, B10 is built before F4; if no, it stays in the backlog.

**Amendments this design needs in `AGENTS.md`.** Made in this PR, as their own commit. Three lines:

- the **Deploy** row of the tech-stack table, to name the launcher and the Windows package beside Docker (before B8);
- **rule 8**, to allow the launcher's messages to a local user in English and Simplified Chinese (before B7);
- **rule 11**, to name `presets.yaml` among the configuration files read at startup (before B6).

## 16. Follow-ups (not in this design)

To bring other texts into line once this is approved:
- Backlog entries to update: "Frontend shell and Docker", "Allowed origins" (closed by 9.5), "Trash and restore" (split into G8a and G8b), "Provider presets" (brought forward as G4), "Outbound proxy" (G15).
- `server/app/locales/zh-CN.json`: the export heading 大纲 → 脉络, and any word the owner changes in 12.3.
- `server/README.md`: the trial guide creates only a `user` account; say how that work moves into the package (section 8).

Cut from the first version, to be picked up when real use asks for them:
- a side view of cards and ideas beside the outline;
- drag and drop in the tree; shortcuts beyond moving, saving and adding;
- automatic merging of edits that touch different fields;
- windowing for very large outlines, with a measured target;
- revision history inside an exported project file, as an option on the export screen;
- the playground as a screen.

Other:
- Revisions for ideas, rules and the settings document (6.7).
- Search inside node bodies (11.4).
- Progress over SSE for runs (6.8).
- A CLI command to clear a login lock (backlog).
- Step 3 of `adoption-undo.md` (adopting again after an undo needs revision handling) is on that design's own order; F9 states what it shows when adopting again is refused.
- The scene workbench design, which uses sections 4.9 and 6.
