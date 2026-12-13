# Frontend and one-command start — design

> 中文摘要：这份文档规定网页界面的结构，以及"一条命令（或双击一下）就能在自己电脑上用起来"的做法。只定结构，不定长相；长相由最后一节的"视觉任务书"交给三位设计师各出一版，由所有者挑。
>
> - **界面以脉络为中心。**进入一个项目，看到的就是脉络；人物卡、点子池、项目设置、导入导出都围着它。求助、看方案、改一改再采纳，全在脉络这一屏完成。
> - **第一版包含：**登录、项目列表、脉络（含现有的全部求助工具和采纳）、卡片、点子池、项目设置与规则、模型密钥与用量、导入导出。场景工作台之后单独设计，这里只给它留好位置。
> - **第一次使用不需要打开终端：**启动后浏览器自动打开，在网页里建账号、填模型密钥、选模型。选模型不需要手改配置文件，因为每把密钥本来就可以自带"快档 / 强档用哪个模型"。
> - **一条命令启动：**一个启动器负责建数据目录、生成主密钥、升级数据库（升级前自动备份）、启动服务、打开浏览器。它有两种包装：Docker，和给没有 Docker 的 Windows 用户的免安装压缩包。
> - **主密钥丢了不会丢稿子。**主密钥只用来加密模型密钥；丢了只需要把模型密钥重新填一遍。稿子在数据库文件里，备份数据库文件才是关键。
> - **现在只在本机用，但不堵死以后上线：**界面只用相对地址，服务地址、Cookie、来源校验都由一个"公开地址"设置推出来。
> - 文档里列出了挡路的后端缺口（共 9 项）和最小补法，以及按 PR 切好的施工顺序。
>
> 需要所有者拍板的事在第 15 节。

Status: **proposed**; approved when this PR is merged. Author: architect. Tasks are cut from section 13.

All examples are invented (`AGENTS.md` rule 1).

## 1. Scope

This phase ends at finished text. The interface covers what the backend can already do, on screen, for one author on their own machine.

**First version:** sign-in, project list, the outline with every existing help tool and adoption, cards, the idea pool, project settings and rules, model keys and usage, import and export, first-run setup.

**Not here:** the scene workbench (its own design; section 4.9 reserves its place), storyboard and other media outputs, organisations, `guide`, the passage reviews, online verification, the admin console, API tokens. Nothing in this design makes them harder.

**Who it is for today:** one author who writes in Chinese, is not a programmer and works on Windows. That fixes three priorities: the default path never needs a terminal or a hand-edited file; every message is in plain Chinese; nothing is lost when something goes wrong (a failed save, a closed tab, a restart).

**Later hosting must stay possible.** Section 9 lists what the local start assumes and how each assumption is lifted.

## 2. Principles

1. **The outline is the home of a project.** Every other project screen is reached from it and returns to it. Help is started from a place on the outline and its results are read beside that place.
2. **The author's text is never lost silently.** An edit is either saved, or visibly unsaved and kept in the browser until it is saved or discarded.
3. **Nothing is written without the author's act.** Model output is shown as proposals; only adoption writes. The interface never adopts, dismisses or re-runs on its own.
4. **Money is shown honestly.** A cost is the server's number or the word "unknown", never a client estimate (`AGENTS.md` rule 7).
5. **The backend is the authority.** Limits, validation and translated error messages come from the server. The client repeats a limit only to warn early, and takes the limit from the generated API types.
6. **One way to do each shell job.** One API client, one error handler, one run poller, one draft store. Screens do not write their own.

## 3. Screens and movement

### 3.1 Map

| Route | Screen | Backend |
| --- | --- | --- |
| `/setup` | First-run setup (section 8) | new, section 7 |
| `/login` | Sign-in | `POST /api/auth/login` |
| `/password` | Forced or voluntary password change | `POST /api/auth/password` |
| `/projects` | Project list; create, rename, delete, import a bundle | `/api/projects`, `/api/projects/import` |
| `/p/:project` | **Outline** (the project's home) | `/outline/nodes`, `/assist/runs` |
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
- Inside a project the outline stays one step away from every screen. Cards and ideas can also be opened **beside** the outline (a side view) without leaving it, because the common need is to look something up while working on a node.
- The account screens are outside projects and return to where the author came from.

## 4. The screens

Regions are described by what they do. Where they sit and how they look is for the visual direction (section 14).

### 4.1 Outline

Four regions:

1. **Tree** — the placed nodes, up to four levels, in the author's order. Each row shows title, state (`fixed` / `rough` / `open`), pin, whether it came from an adoption, and a marker when a help result refers to it.
2. **Unplaced** — fragments without a position, in their explicit order. A node moves between tree and unplaced in both directions.
3. **Node** — the selected node: title, body, purpose, state, pin, the cards involved. Edited in place (section 6.7).
4. **Help** — start a tool, watch a run, read results, adopt. Also the history of runs for this project.

**Selecting an anchor.** A tool's anchor decides which tools are offered:

| Selection | Anchor sent | Tools offered |
| --- | --- | --- |
| Nothing | `{}` | `arrange`, `enrich_cast`, `stress_test`, `import_outline`, `free_question` |
| One node | `{node_id}` | `justify`, `flesh_out`, `ground_emotion`, `free_question` |
| A stretch between siblings (from one node to a later sibling, or an insertion point) | `{parent_id, after_id, before_id}` | `bridge`, `enrich_cast`, `stress_test`, `import_outline`, `free_question` |

A tool that cannot run on the current selection is shown disabled with the reason ("choose two nodes to bridge between"), not hidden: the author should learn what exists.

**Tool inputs.** `bridge`, `flesh_out`, `ground_emotion`, `enrich_cast`, `stress_test`, `arrange`: an optional note. `justify`: what must be true (required) and what it is for. `free_question`: the question, and whether options are wanted. `import_outline`: pasted text up to 30 000 characters, with a warning above 12 000. Every tool also takes selected cards and the `auto_context` switch, shown as "also send these cards" and collapsed by default.

**Results, by item kind:**

- **Option** — title, expected or surprise, the proposed nodes, then the reasons in fixed order: holds because, draws on, does, sets up, costs, conflicts with. `conflicts_with` is never collapsed when it is not empty. `justify` adds why it happens, why it lasts and the kind of cause; `enrich_cast` figures add the figure's fields and its proposed card.
- **Answer** — text (`free_question`, and the gap reading of `enrich_cast`).
- **Finding** (`stress_test`) — check, severity, problem, suggestion, and the node or nodes it concerns; choosing a finding selects those nodes in the tree.
- **Ordering** (`arrange`) — shown as a preview of the outline with the moves applied, each move with its reason; leftovers and idea notes listed below.

Options of one run can be compared side by side. Every item can be given a state (`dismissed`, `ignored`, `fixed`) and a note; these are the author's record and are saved with `PATCH …/items/{id}`.

**Adoption** is always a visible two-step act: *review, then write*.

1. The author opens an option for adoption. Its nodes become an editable draft: change text, state, pins and cards, delete a node, reorder.
2. Proposed cards (`enrich_cast`) are shown with the nodes and can be edited or left out; nodes refer to a not-yet-created card by its local key (`new:0`).
3. Confirming sends `POST …/adopt`. On success the new nodes are highlighted in the tree and the item shows as picked.
4. `assist.outline_changed` (409): the interface names the nodes that changed since the run started and asks once whether to adopt anyway; yes re-sends with `accept_changes: true`.
5. `assist.anchor_changed` (409): adoption is impossible at that place. The draft is kept; the author can copy its nodes to the unplaced list (ordinary bulk create) or run the tool again.
6. `assist.already_adopted`: the item is shown as picked, with a way to find its nodes (`GET /nodes?origin_item_id=…`).

For node tools the dialog offers "mark this node as settled" (`fix_anchor`). For `arrange` the draft is the list of moves, each of which can be dropped before confirming.

**From a finding.** "Make this a hole" creates an `open` node at that place; "find a way" starts `bridge` or `justify` with the finding's nodes as anchor and its problem as the note. Both are ordinary calls made by the client; the finding is then marked `fixed` or left open by the author.

**To the idea pool.** Any option can be sent to the idea pool (create idea, then mark the item `dismissed`). A finding the author rejects on principle can be turned into a project rule from the same menu.

**Runs.** The history lists runs newest first with tool, anchor title, status, and cost. Deleting a run says plainly that its content is erased and that adopted nodes stay.

### 4.2 Cards

List by kind (character, place, faction, item, lore) with search; one card at a time with its kind-specific fields, aliases, provenance, sources, the `secret` flag and extra fields. Saving sends the card's `revision`; a note for the history is optional. History lists revisions, shows a past one, and restores it. Relations and place parents are chosen with a search picker; a reference that reads as missing is shown as missing, not hidden.

### 4.3 Idea pool

A fast capture box that is always reachable inside a project (one shortcut, one field, Enter to save), a list filtered by status, tag and text, and tag counts. An idea can be turned into an unplaced outline node (create node, then mark the idea as the author chooses). The period check and online verification are later; the `verification` field is shown when present and otherwise takes no space.

### 4.4 Project settings and rules

Settings form: theme, genres (up to five, with a name when "other" is chosen), tags, target forms, logic and setting rigour, plus project name and writing language. Rules: a list with add, edit and delete, each rule optionally limited to one check. The settings document is saved whole (`PUT`).

### 4.5 Model keys

Per key: provider, label, masked key, base URL (compatible providers only), the model for the fast tier and for the strong tier, priority, monthly cap, status. Actions: add, edit, disable, test, delete. The delete dialog says that the key is wiped and the record stays for the usage history. The screen states once, in plain words, where keys are stored and that whoever holds both the master key and the database can read them (`AGENTS.md` rule 6).

**Test** makes one small real call through `POST /api/playground/generate` with that key and model and a fixed prompt, and shows success with the measured cost, or the server's error. It runs only when the author presses it, and the button says it makes a billed call.

The playground as a free-form screen is not in the first version; nothing here needs it.

### 4.6 Usage

The month's totals by key and by model, and the list of actions with their calls. Every total is shown as "known cost, plus *n* calls of unknown cost"; an unknown is never drawn as zero. Amounts arrive as decimal strings and are displayed as they are; the client does no arithmetic on money (section 7, G5 adds the month's grand total on the server).

### 4.7 Import and export

Export: Markdown or bundle; whole project, one node with its subtree, or selected cards; bundle history on request. The file is downloaded by the browser from `GET …/export`. The screen says what is never exported (keys, usage).

Import: a bundle is imported from the project list and always becomes a **new** project; the result screen lists dropped references. Outline text from elsewhere is pasted on the outline screen through `import_outline`. The transfer screen points to both so the author finds them from either side.

### 4.8 Deleting, and the trash

Today nothing deleted can be brought back through the API. Until G8 exists, every delete dialog says so and, for a project or a subtree, offers "export first". With G8 there is one trash view per project (nodes, cards, ideas, rules) and deleted projects on the project list.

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
| `free_question` | Anywhere | Answer; options if asked | Options as for `bridge` or the node tools |
| `bridge` | A stretch | 3–5 options | Nodes between the two ends |
| `justify` | A node | 3–5 options with the two "why" fields | Children of the node; may settle it |
| `flesh_out` | A node | 2–3 options of 3–7 beats | Children of the node |
| `ground_emotion` | A node | 3–5 options | Children of the node |
| `enrich_cast` | A stretch or the whole outline | Gap reading, 3–5 figures | The figure's card and its side-line nodes |
| `stress_test` | A stretch or the whole outline | Up to 12 findings | Nothing; findings lead to a hole or to another tool |
| `arrange` | Whole outline, when unplaced nodes exist | 1–3 orderings | Positions for unplaced nodes, plus the gaps as `open` nodes |

An empty outline offers exactly two starts: "paste an outline" and "add the first node". `guide` joins them when it is built.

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
| Long lists | TanStack Virtual |
| Accessible primitives (dialog, menu, popover, tabs) | one unstyled primitives library, chosen in the shell PR after the visual direction is picked |
| Drag and drop | one library with keyboard support, chosen in the outline PR |
| Tests | Vitest, Testing Library, MSW, `vitest-axe`; Playwright for the smoke test |

No global state library: server state lives in the query cache, the rest in the URL and in component state. No CSS framework is fixed here; styles are plain CSS over design tokens, so the chosen visual direction is a token set and a component skin, not a rewrite. Adding any other runtime dependency needs a line in the task file.

### 6.3 Session

- The session is the existing HttpOnly cookie. The client never sees or stores a token. All calls go to the relative path `/api/…` with credentials included; there is no configurable API base URL in the built app.
- On load: `GET /api/meta` (G2), then `GET /api/auth/me`. `401` → `/login` (or `/setup` when setup is required). `must_change_password` → `/password`, and nothing else is reachable.
- Any later `401 auth.authentication_required` clears the query cache and goes to `/login`, remembering the path. Unsaved drafts stay in the draft store and are offered again after sign-in.
- `403 auth.password_change_required` → `/password`. `403 auth.origin_not_allowed` → a full-page message that the app was opened at an address the server does not accept, with the right address from `meta.public_url` as a link. This is the error a local user gets by typing `localhost` instead of `127.0.0.1`, so it must be explained and not shown as a failed save.
- A failed sign-in always shows the same message (the server does not say why). After repeated failures the screen adds that the account may be locked for fifteen minutes.
- Sign-out calls the API, clears the query cache and this user's drafts, and goes to `/login`.

### 6.4 API client and types

- `server` exports its OpenAPI document with a command (`python -m app.cli openapi`, G5), written to `web/src/api/openapi.json` and **committed**. `pnpm gen:api` turns it into `web/src/api/schema.d.ts`, also committed.
- CI fails when either file is stale: the server job regenerates the document and diffs it; the web job regenerates the types and diffs them. A backend PR that changes the API therefore shows the change in a reviewable file, and the frontend build breaks where it is affected.
- All calls go through one `api` object built on those types. Screens never call `fetch`.
- Several routes return untyped objects today (entities, usage, playground, and the `content` of assist items). G5 gives them response models and publishes the per-tool item schemas. Until then the client declares the few missing types by hand in one file, `api/untyped.ts`, which G5 deletes.
- The client adds `Accept-Language` from the interface language (it matters before sign-in; afterwards the server uses the account's locale).
- Lists are paged with `offset` and `limit` (at most 100). The client loads pages on demand; it does not fetch "everything" in a loop except where a screen needs the whole set and says so (the card picker searches on the server instead).

### 6.5 Errors

Every non-2xx answer is parsed into one `ApiError {status, code, message, params}`. A response that is not the envelope (a proxy page, a network failure) becomes `code: "network"` or `"unexpected"` with a local message.

- **Behaviour is chosen by `code`, text by `message`.** The server's message is already in the user's language and is shown as it is. The client holds its own text only for what the server cannot say: network failure, and the field-level `type` values in `validation_failed` (`params.errors[{field, type}]`), mapped in `locales/*/errors.json` with a general fallback.
- Where an error is shown: field errors on the field; a failed save beside the save control, with the draft kept; a failed load in the region that failed, with retry; anything unexpected as a toast plus the error boundary for render failures. A `404` on a project or node shows "not found" in place and a way back; it is also what another user's record answers, and the client treats the two alike.
- Codes with their own handling: the three `auth.*` codes above, `revision_conflict` (6.7), `assist.outline_changed`, `assist.anchor_changed`, `assist.already_adopted`, `assist.too_many_runs` (the start button explains that two runs are already going), `ai.no_credential_for_tier` and `ai.no_usable_credentials` (a link to the keys screen), `import.too_large`, `import.unsupported_version`.
- Nothing the author wrote is put into an error report, a console log or an analytics call. There is no telemetry.

### 6.6 Locales

- Interface language: the account's `locale`; before sign-in the browser's language, where any `zh*` maps to `zh-CN`. Changing it in the account screen saves with `PATCH /api/me` and switches at once.
- The document's `lang` follows the interface language. Regions holding the author's text carry the project's writing language as their own `lang`, so fonts, line breaking and screen readers treat Chinese content correctly under an English interface and the reverse.
- No string in a component. Keys exist in both `en` and `zh-CN`; a test compares the key sets of every namespace and fails on a difference or an unused key. Codes from the API (genres, target forms, states, tools, checks, providers, statuses, severities) are translated on the client under `common:codes.*`; a test fails when a code in the generated types has no translation.
- Dates and numbers through `Intl` in the interface language. Times are shown in the browser's zone; the usage month is a UTC month and is labelled so.
- Chinese text is written for this reader: plain words, no English jargon where a Chinese word exists (密钥, 脉络, 采纳). The term list is section 12.3.

### 6.7 Unsaved and conflicting edits

**Saving.** A text field keeps a local draft from the first keystroke. The draft is saved when the author leaves the field, presses Ctrl+S, or stops typing for a few seconds; state, pin and card changes save at once. A save state is always visible near the field: saved, saving, not saved (with the reason and a retry).

**The draft store.** Unsaved drafts are kept in the browser's `localStorage` under the user's id, keyed by resource and the revision they were based on, and removed when saved, discarded or on sign-out. A reload, a crash or an expired session therefore does not lose text. On opening a resource with a stored draft the editor shows it as unsaved work, never as the saved content. Leaving the page with a save in flight triggers the browser's leave warning.

**Revisions.** Cards already require `revision` on change. Outline `PATCH`, move and delete will require it too and answer `409 revision_conflict` with `current_revision` (a separate PR; the shell PR after it assumes it). The client sends the revision it loaded.

**On `revision_conflict`** the client reloads the resource and compares:

- the author's draft changed only fields the other change did not touch → the draft is re-applied on the new revision and saved, and a note says the node was also changed elsewhere;
- both changed the same field → a dialog shows both texts side by side: keep mine, keep the other, or copy mine to the clipboard and keep the other. Nothing is merged inside a text field;
- the resource was deleted (`404`) → the draft is offered as a new unplaced node or a copy to the clipboard.

A move or delete that conflicts reloads the tree and asks again; it is never retried automatically.

With one author, conflicts come from a second tab and from adoption landing while a node is being edited. After any adoption, move or bulk create the client refetches the tree; open editors keep their drafts and go through the same comparison.

**No revision exists** for ideas, rules and the settings document; the last write wins. Acceptable for one author; listed as a follow-up, to be closed before organisations.

### 6.8 Runs

One poller for every run:

- Starting a run returns `202`; the run appears at once in the help region as queued.
- While `queued` or `running`: `GET …/runs/{id}` every 1.5 s for the first 30 s, then every 4 s. Polling stops while the tab is hidden and resumes with an immediate fetch.
- On load, the client lists runs with status `queued` and `running` and attaches the poller, so a reload or a second tab picks up runs in progress. The global header shows that a run is going, on every screen, and takes the author to it.
- Terminal states are shown in words: succeeded; succeeded in part (`partial`, some items could not be read); failed, with the server's message; cancelled; interrupted ("the server restarted; run it again"). There is no automatic re-run, because a re-run is a billed call.
- Cancel is always available while a run is active. The author can keep working during a run; nothing is locked.
- The poller is behind one hook. Progress over SSE can replace the polling later without touching screens.

### 6.9 Loading and empty states

- A region that is loading keeps its frame and shows a placeholder of the right shape; the whole page never blanks after the first load. Data already in the cache is shown while it is refreshed.
- An empty state says what the thing is for in one sentence and offers the one or two actions that make sense: an empty project list offers "new project" and "import a project file"; an empty outline, section 5; no keys, a link to the keys screen from wherever a tool would be started.
- A tool cannot be started without a usable key for its tier. The start control says so before the author types a long note, not after.

## 7. Backend gaps and the smallest answer to each

Each is a backend task unless marked. None changes a hard rule.

| # | Gap | Smallest answer | Review |
| --- | --- | --- | --- |
| G1 | The server does not serve the web app. | Mount the built files (`INKSTAGE_WEB_DIR`) at `/`, with every non-`/api` path answering `index.html`; hashed assets cached for long, `index.html` never. Add security headers for these responses: a content security policy that allows only same-origin scripts, styles, images and connections, `frame-ancestors 'none'`, `X-Content-Type-Options`. `/docs` keeps working. | final (exposure) |
| G2 | A browser cannot tell the server's version or whether setup is needed. | `GET /api/meta`, public: `{version, setup_required, public_url, supported_locales, default_locale}`. No other information. | with G3 |
| G3 | The first account is created only from the CLI. | `POST /api/setup` `{token, email, password, display_name, locale}` creates the `admin` through the same service as `create-admin`, with its audit entry, and signs in. It works only while no admin exists and only with the **setup token**: a random value the launcher creates for that start, never stored in the database, shown in the launcher's window and carried in the address the launcher opens (in the URL fragment, which is not sent to the server or logged). Without the launcher (a hosted server) the operator reads the token from the server log or keeps using the CLI. After the admin exists the route answers `404`. | final (accounts) |
| G4 | "Choosing models" looks like hand-editing `models.yaml` (rule 11). | It does not have to be: a credential's own `tier_models` already names the model for each tier and is tried before the catalogue. The keys screen writes that field, so rule 11 is untouched and no file is edited. What is missing is knowing what to type. Bring forward the backlog item **provider presets**: `server/config/presets.yaml`, read at startup and read-only, served by `GET /api/model-presets` to signed-in users: per preset a name, provider, base URL, suggested fast and strong model ids, and known gaps. A preset's base URL passes the same validation as a typed one. The screen fills the form from a preset and the author can overwrite every field. | final (credentials, outbound URLs) |
| G5 | API types cannot be generated for every route. | Response models for entities, usage and playground; the per-tool item content models published as named schemas in the OpenAPI document; `python -m app.cli openapi` prints the document. Add the month's grand total to the usage summary (`known_cost_usd`, `unknown_cost_calls`, as elsewhere) so the client never adds money. | coordinator |
| G6 | Cost is unknown for any model without a line in `pricing.yaml`. | Keep it unknown (rule 7) and say so on the keys screen. The launcher copies the pricing example into the config folder on first start and the keys screen tells where that file is; editing it stays an operator act. Prices in presets are **not** added: a stale price shown as a cost is worse than "unknown". | — |
| G7 | Outline changes carry no revision. | In progress in another PR (`revision` on PATCH, move, delete; `409 revision_conflict`). | — |
| G8 | Nothing deleted can be restored. | Restore endpoints for entities (with the place-cycle check from the backlog), outline subtrees (restored as unplaced when the old place is gone), ideas, rules and projects, plus `deleted=true` list filters. One task, after the first screens. | coordinator, unless it changes scoping |
| G9 | The admin's password is reset only from the CLI (rule 4), and a lockout cannot be cleared. | No web route (the rule stands). The Windows package ships a "reset password" entry that runs the CLI in a window and asks for the new password there. Restarting the server clears a lockout, because the counter is in memory; the sign-in screen says so. The CLI command to clear a lock stays in the backlog. | — |

Checked and found sufficient: export and import, the outline tree in one request, run listing by status for the poller, item notes and states, adoption including cards, credential masking and revocation, the error envelope, locale handling.

To verify in the keys task: that revoked credentials are still returned by the credentials list (the usage screen needs their labels). If not, the usage summary should carry the label.

## 8. First-run setup

Reached automatically when `meta.setup_required` is true. Three steps, each of which can be left and resumed; only the first is required.

1. **Account.** Interface language (Chinese preselected from the browser), email, display name, password twice (at least 10 characters). The screen explains that the email is only a sign-in name on this machine and that nothing is sent anywhere. Sends `POST /api/setup`.
2. **A model key.** Choose a preset or "other (OpenAI-compatible)", paste the key, confirm the two models. "Test" makes the one small call of section 4.5 and shows the result. Errors are the server's (`credentials.invalid_base_url`, `ai.auth_failed`, …) with a plain hint for each. A note states where the key is stored, that it is encrypted with the master key on this machine, and what a lost master key means (section 9.4).
3. **A first project.** Name and writing language (Chinese preselected), then the outline's empty state. "Import a project file" is offered beside it.

Skipping step 2 is allowed: the outline, cards, ideas and export work without a key. The header then shows "no model key yet" until one is added.

What still needs a terminal or a file, by design: resetting the admin password (G9); editing prices (G6); changing where data lives or the address the server listens on (section 9.2). None is on the path of ordinary use.

## 9. One-command start

### 9.1 The launcher

One entry point, `python -m app.launch`, in the server package. It is the only thing the two packagings wrap, so they cannot drift apart. In order:

1. Resolve the **home folder** (9.2) and create it on first start.
2. Create the master key on first start (9.4).
3. Build the settings: data directory, master keys, public URL, and from the public URL the allowed origin and whether cookies are `Secure` (9.5). Values already present in the environment win, so an operator can override anything.
4. If the database is behind the code: back it up (9.6), then migrate. If it is **ahead** of the code (an older program started on newer data), stop with a message saying so; never run.
5. Start the server (single process) and wait for `GET /api/health`.
6. Open the browser at the public URL — at `/setup#token=…` while no admin exists — unless told not to (`--no-browser`, and always in Docker).
7. On stop (window closed, Ctrl+C, container stop) shut down cleanly so running runs are recorded as interrupted.

Startup failures are printed as one plain sentence each, in the language of the operating system where it is Chinese, else English: port in use, data folder not writable, database newer than the program, master key missing while encrypted keys exist. These are CLI output and exempt from the locale rule, but the Windows user reads them, so Chinese is provided.

### 9.2 Where things live

| | Windows package | Docker | From source |
| --- | --- | --- | --- |
| Program | The unpacked folder; replaced on upgrade | The image | The checkout |
| Home folder | `%LOCALAPPDATA%\Inkstage` | Volumes | `../data` as today, unless set |
| Data (`INKSTAGE_DATA_DIR`): database, backups | `<home>\data` | volume `inkstage-data` | `<home>` |
| Config: master key file, optional `models.yaml`, `pricing.yaml`, `presets.yaml`, `launch.toml` | `<home>\config` | volume `inkstage-config` | `server/.env` as today |

- There is still exactly one data directory. The config folder holds no user content.
- **Data never sits inside the program folder**, so replacing the program cannot delete it.
- The default is not the Documents folder: Documents is often synchronised by a cloud drive, and a synchronised SQLite database in WAL mode can be corrupted. The backup (9.6) is what goes to Documents or a USB stick.
- `launch.toml` holds the few things a local user may want to change without environment variables: port, data directory, public URL. It is optional and is read by the launcher only.

### 9.3 Packaging

**The web app** is built once (`pnpm build`) and its output is copied into both packages; the server serves it (G1). Server and web are always released together under one version, shown in the interface from `meta.version`.

**Docker.** One image built in two stages (web build, then server with the built files). `docker compose up` is the one command. The compose file publishes the port on `127.0.0.1` only, mounts the two volumes, and passes `INKSTAGE_PUBLIC_URL`. The container's entrypoint is the launcher. A second compose file for hosting (reverse proxy with TLS and a per-address rate limit on `/api/auth/login`) is the deployment task's, not this design's.

**Windows without Docker.** A zip built by CI on a Windows runner: an embedded Python with the locked dependencies already installed, the server, the built web app, and three entries — *Start Inkstage*, *Back up*, *Reset password*. Unpack anywhere, double-click *Start*. No Python, no Docker, no administrator rights, and no network at start. A window stays open while the server runs and says in Chinese: the address, "keep this window open", "close it to stop". Acceptance test for the task: a clean Windows 11 account, offline, from unzip to the setup screen with one double-click.

Known rough edges, stated to the user in the release notes rather than hidden: Windows may warn about files from an unsigned download (code signing costs money; section 15); the first start may trigger a firewall prompt, which can be declined because the server listens on this machine only.

This adds a second packaging to the "Deploy" row of the tech-stack table in `AGENTS.md`. That table is not changed in this PR; the architect amends it in a separate one once the owner agrees (section 15).

### 9.4 The master key

- Created by the launcher on first start with the same generator as `generate-master-key`, written to `<config>\master.key`, readable by the current user only, and passed to the server as `INKSTAGE_MASTER_KEYS` (the rule that keys come from the environment is unchanged; the launcher is what sets the environment). It is never shown in the browser and never sent through the API.
- It sits in the config folder, **not** in the data folder, so that copying or sharing the data folder does not hand over the key with it.
- **What losing it costs:** only the stored model keys. They can no longer be decrypted, and the author deletes them and pastes them again. Projects, outlines, cards, ideas and usage records are not encrypted with it and are unaffected. The interface says this in the keys screen and in setup, in one sentence. Using a key that cannot be decrypted answers `credentials.unreadable`; the keys screen turns that into "this key can no longer be read — add it again".
- **Backing it up** is therefore optional for a local author. *Back up* (9.6) does not include it by default; a switch includes it for people moving to another machine, with the warning that the backup then opens the stored keys.
- The interface and the docs never suggest that keys are safe from someone who has both the key file and the database (rule 6).
- Rotation stays a CLI operation as documented in `server/README.md`.

### 9.5 Address, origin, cookies

- One new setting, `INKSTAGE_PUBLIC_URL`: the address users type. Default for the launcher: `http://127.0.0.1:8000`.
- From it the launcher derives `INKSTAGE_ALLOWED_ORIGINS` (exactly that origin) and `INKSTAGE_COOKIE_SECURE` (true when the scheme is `https`). This closes the backlog note "Allowed origins". Explicit values still win.
- The server listens on `127.0.0.1` unless told otherwise. Listening on other interfaces is an explicit setting and the launcher prints a warning naming what must be in front of it (TLS, rate limit) — the items already on the deployment checklist.
- If the port is taken the launcher stops and says so; it does not pick another, because the origin would change and the cookie would silently stop matching the allowed origin.
- The web app is served from the same origin as the API. There is no CORS, and the existing `SameSite=Lax`, HttpOnly cookie and the origin check on writes are the whole cross-site defence; the content security policy of G1 is the defence against injected script.
- `localhost` and `127.0.0.1` are different origins. The launcher always opens the configured one, and the interface explains the mismatch when it meets it (6.3).

**Nothing here blocks hosting.** A hosted server sets `INKSTAGE_PUBLIC_URL=https://…`, runs behind a proxy, uses PostgreSQL through `INKSTAGE_DATABASE_URL`, and takes its master key from its secret store instead of a file. The web app has no address built in. What hosting still needs is already listed elsewhere and unchanged: the login rate limit and lockout redesign, the admin console API, API tokens.

**Development.** `pnpm dev` runs Vite with `/api` proxied to the server. The browser's origin is then the Vite address, so the developer's `.env` adds it to `INKSTAGE_ALLOWED_ORIGINS`. The web README says so.

### 9.6 Backup, upgrade, migration

- **Before every migration** the launcher writes a consistent copy of the SQLite database (the SQLite backup API, not a file copy of a live WAL database) to `<data>\backups\`, named with the time and the schema revision it holds. The last five are kept. If the migration fails the launcher stops and names the backup; nothing is deleted automatically.
- ***Back up*** (also `python -m app.cli backup --to <folder>`) writes the same kind of copy to a folder the user chooses, while the server is running or stopped. This is the file to keep safe. For PostgreSQL the command refuses and points to `pg_dump`.
- **Restore** is: stop, replace the database file with a backup, start. Documented with pictures in the Chinese user guide; not automated in the first version.
- **Upgrade, Windows:** unpack the new version, start it. Data and config are in the home folder and are found again. **Upgrade, Docker:** pull, `compose up`. Both run the migration step above.
- **Downgrade is not supported.** An older program refuses to start on newer data (9.1 step 4) and the message says to restore the backup made before the upgrade.
- The project bundle export stays the author's own, content-level way to take work out and bring it back, independent of all of the above.

## 10. Extension points, step 1

`extension-points.md` step 1 is the loader, router mounting, `GET /api/extensions`, `GET /api/features` with the `feature.locked` error, and the isolation registry accepting extension models. It was planned "together with the frontend shell".

**How it fits the shell.** Two seams, both small:

- **Navigation registry.** Project and account navigation are built from a list of entries `{id, route, label key, order, feature?}` registered by features at start-up. Core screens register themselves this way; the scene workbench will; an extension's screens would.
- **Features hook.** `useFeatures()` answers "is this feature allowed, on trial or locked". An entry or control that names a feature is shown, marked or hidden from that answer. **Core entries never name a feature** — the frontend half of the promise that nothing in the core is gated — and a test asserts it, mirroring the backend test.

`feature.locked` gets a place in the error handler (a dialog with the reason code) when the hook becomes real.

**Does the backend half have to come now? No.** Nothing in this phase is an extension: text outputs are core, and no closed module exists. With no extension installed both endpoints would return empty lists, and the shell behaves identically without them. Building the loader now buys nothing the author can use and spends an architect-reviewed foundation PR.

Recommended: ship the two seams in the shell PR, with `useFeatures()` answering "nothing registered" from a constant and making **no request**. Build step 1 on the backend with the first thing that needs it (the hosted service, or the first closed module), and switch the hook to the endpoints then; no screen changes. This departs from the sentence in the approved design and from the backlog entry, so it is the owner's call (section 15). If the owner prefers the original plan, step 1 is task B5 in section 13 and can run in parallel with everything else.

## 11. Accessibility, keyboard, Chinese text, large outlines

### 11.1 Accessibility

- Target: WCAG 2.2 level AA. Everything works with the keyboard alone and at 200 % zoom; focus is always visible; nothing is conveyed by colour alone (node state has a shape or a word as well); motion respects the reduced-motion setting.
- The tree follows the ARIA tree pattern (roving focus, level, position, expanded state announced). Dialogs trap and return focus. Run status changes and save results are announced through a polite live region.
- Component tests run an automated accessibility check; the review of each screen PR includes one pass with the keyboard only.

### 11.2 Keyboard

The outline is used for hours, so its main actions have keys. All of them are also in menus, and a help sheet lists them (`?`).

| Action | Key |
| --- | --- |
| Move through the tree; open and close a level | arrow keys |
| Edit the title; open the body | F2; Enter |
| New sibling after; new child | Ctrl+Enter; Ctrl+Shift+Enter |
| Move the node up or down; in or out a level | Alt+↑ / Alt+↓; Alt+→ / Alt+← |
| Extend the selection to a stretch of siblings | Shift+↑ / Shift+↓ |
| Cycle state; pin | Ctrl+. ; Ctrl+Shift+P |
| Ask for help on the selection | Ctrl+K |
| Capture an idea | Ctrl+I |
| Save now; leave an editor | Ctrl+S; Esc |

**Input methods.** No shortcut and no Enter-to-submit fires while an input method is composing text (`isComposing`). Single-letter shortcuts are not used inside or outside text fields, so typing pinyin can never trigger an action. This is tested.

### 11.3 Long Chinese text

- Text regions for the author's writing use a comfortable measure (about 32 to 40 Chinese characters a line), generous line height, system CJK fonts (no web font download, so it works offline and loads at once), strict line breaking so punctuation does not start a line, and no italics for Chinese.
- Length counters count what the server counts: Unicode code points, not UTF-16 units. A counter appears as the limit comes near (title 200, body 4 000, purpose 1 000, rule 500, note 500).
- Text areas grow with their content; a 4 000-character body is edited in focus mode without a scroll box inside a scroll box.
- Pasting keeps line breaks and removes control characters the server would refuse, with a note when something was removed.
- Text the model produced is rendered as plain text. Nothing from the API is inserted as HTML.

### 11.4 Large outlines

- The tree is fetched once without bodies (`GET /nodes`), flattened to the visible rows and virtualised. Bodies and purposes are loaded per node when selected and kept in the cache. Target: 2 000 nodes scroll, expand and move without visible delay on an ordinary laptop; a test fixture of that size is part of the outline PR.
- Which levels are open, the selection and the scroll position are remembered per project in the browser.
- A move updates the tree at once and is rolled back with a message if the server refuses. After every move, bulk create or adoption the tree is refetched, since renumbering can touch many rows.
- Filter by title, state and pin on the client. Searching inside bodies needs a server endpoint and is a follow-up.
- Drag and drop is an addition to the keyboard moves, never the only way; dropping deeper than four levels or into a node's own subtree is refused before the request.

## 12. Testing

### 12.1 What runs

| Level | Tool | Covers |
| --- | --- | --- |
| Unit and component | Vitest, Testing Library | Every feature: rendering from typed fixtures, forms, the error handler, the draft store, the conflict comparison, the poller with fake timers |
| API contract | MSW handlers typed from the generated schema | A handler that drifts from the API stops compiling |
| Static | TypeScript strict, ESLint (including the import-boundary rule), Prettier | |
| Locales | A Vitest suite | Same keys in `en` and `zh-CN`; no unused or missing key; every API code translated |
| Accessibility | `vitest-axe` in component tests | Each screen's main states |
| Smoke | Playwright against the real server on SQLite, with the built app served by it | Setup with the token, sign-in, forced password change, create a project, add and move nodes, edit with a conflict from a second page, export, sign out |

No test calls a model provider. Flows that need model output (runs, results, adoption) are tested with scripted API responses in MSW; the server side of those flows is already covered by the backend suite with the fake adapter. If a later task wants them in the smoke test, it adds a test-only way to start the server with the fake adapter, never a real key.

Fixtures are short invented samples. CI gains one web job (install, lint, type check, test, build, generated-file checks) and the smoke job.

### 12.2 What must be tested in the shell PR

401 at load and mid-session; forced password change locks every other route; origin mismatch page; error envelope and non-envelope answers; validation errors land on fields; language switch; draft survives a reload and a re-sign-in; drafts cleared on sign-out; poller start, slow-down, hidden tab, terminal states, pickup after reload; no core navigation entry names a feature.

### 12.3 Terms (Chinese interface)

Fixed so three designers and every later task use the same words:

| English | 中文 |
| --- | --- |
| outline / node | 脉络 / 节点 |
| fixed / rough / open | 已定 / 初步 / 待定 |
| pinned | 必须到达 |
| unplaced | 未定位置 |
| card | 卡片（人物、地点、势力、器物、设定） |
| idea pool | 点子池 |
| help tools | 求助 |
| option / finding | 方案 / 问题 |
| adopt | 采纳 |
| run | 一次求助 |
| model key | 模型密钥 |
| fast tier / strong tier | 快档 / 强档 |
| usage, cost unknown | 用量，费用未知 |
| bundle | 项目文件 |

Tool names: 导入大纲 `import_outline`、自由提问 `free_question`、接续 `bridge`、立住 `justify`、细化 `flesh_out`、情感落地 `ground_emotion`、丰富群像 `enrich_cast`、推演检查 `stress_test`、排序 `arrange`. The owner may change any of these words; they live in the locale files.

## 13. Build order

One line is one PR. **Review** follows `docs/workflow.md` rule 2: "final" means coordinator review, then architect final review.

**Backend and packaging (B)** — independent of one another unless noted; all can start now.

| # | Task | Needs | Review |
| --- | --- | --- | --- |
| B0 | Outline `revision` on PATCH, move, delete (in progress elsewhere) | — | as set there |
| B1 | Typed responses, item schemas, `cli openapi`, usage grand total (G5) | — | coordinator |
| B2 | Serve the web app, security headers, `GET /api/meta`, `INKSTAGE_PUBLIC_URL` and derived origin and cookie settings (G1, G2, 9.5) | — | **final** |
| B3 | Setup endpoint with the setup token (G3) | B2 | **final** |
| B4 | Provider presets and `GET /api/model-presets` (G4) | — | **final** |
| B5 | Extension points step 1 — only if the owner decides it comes now (section 10) | — | **final** |
| B6 | Launcher: home folder, master key file, backup before migration, `cli backup`, browser opening (9.1, 9.4, 9.6) | B2, B3 | **final** |
| B7 | Docker image and local compose file | B6, F1 | **final** |
| B8 | Windows package built in CI | B6, F1 | **final** |
| B9 | Trash and restore endpoints (G8) | — | coordinator |

**Frontend (F)**

| # | Task | Needs | Review |
| --- | --- | --- | --- |
| F1 | Web skeleton: Vite, TypeScript strict, ESLint and Prettier, Vitest, i18next with both locales and the parity test, design tokens file, generated API types with the CI drift checks, web CI job | B1 for full types (can start before, with `api/untyped.ts`) | **final** |
| F2 | Shell: API client and error handler, session and route guards, sign-in, password change, account screen and language switch, app frame with the navigation registry and the features seam, loading / empty / error components, draft store, conflict dialog, run poller, project list with create, rename, delete and bundle import | F1; the chosen visual direction | **final** |
| F3 | Setup screens (account, key, first project) | F2, B2, B3 | coordinator |
| F4 | Model keys with presets and test | F2 (B4 for presets) | coordinator |
| F5 | Usage | F2 | coordinator |
| F6 | Outline I: tree (virtualised, keyboard, ARIA), unplaced list, node region with editing, drafts and conflicts | F2, B0 | coordinator |
| F7 | Outline II: create, move, delete, stretch selection, drag and drop, filter | F6 | coordinator |
| F8 | Help I: start a tool from an anchor, run status and history, results for options, answers and the D3 fields, item state and note, `import_outline` and `free_question` end to end | F6 | coordinator |
| F9 | Help II: adoption with editing for `bridge`, `justify`, `flesh_out`, `ground_emotion`; the changed-outline and changed-anchor paths; send to idea pool | F8 | coordinator |
| F10 | Help III: `enrich_cast` figures with cards, `stress_test` findings and what follows from them, `arrange` preview and adoption | F9 | coordinator |
| F11 | Cards: list, search, editor per kind, history and restore, the side view on the outline | F2 | coordinator |
| F12 | Idea pool, quick capture, idea to node | F2 | coordinator |
| F13 | Project settings and rules | F2 | coordinator |
| F14 | Export and the transfer screen | F2 | coordinator |
| F15 | Trash view | B9 and the screens it covers | coordinator |
| F16 | Smoke test, accessibility pass over all screens, Chinese user guide for start, backup and upgrade | all above | coordinator |

**Parallelism.** B1–B4 and F1 start together. After F2: F4, F5, F6, F11, F12, F13 and F14 in parallel (six independent screens). The outline chain F6 → F7 and F6 → F8 → F9 → F10 is the critical path; F7 and F8 can run side by side. B6–B8 run alongside the screens. **First usable point for the owner:** F2 + F4 + F6 + F8 + F9 on a server started by B6 — sign in, add a key, see the outline, ask for a bridge, adopt it.

**Before F2:** the owner picks a visual direction from section 14. F1 does not depend on it.

Final reviews in total: B2, B3, B4, B6, B7, B8, F1, F2 (and B5 if built).

## 14. Visual brief

For three designers working independently from this section alone. Each delivers one visual direction as a static HTML mockup. The owner compares them and picks one, or parts of several. **Taste is open:** mood, colour, type, density, layout of regions, and whether the result feels like a study, a workshop or something else are yours to propose. What follows fixes only what must be the same so the three can be compared fairly.

### 14.1 Who it is for

A novelist who writes long fiction in Chinese and is not a programmer. They will sit in this interface for hours at a stretch, mostly reading and deciding: reading their own outline, reading what a model proposes, comparing, editing a little, accepting or refusing. It runs in a desktop browser on Windows, on a laptop or a large monitor. It is their private working desk, not a product page.

### 14.2 What to deliver

- **One self-contained HTML file** (CSS and any script inside it). No network requests of any kind: no web fonts, no CDN, no remote images. Use fonts a Windows machine already has for Chinese.
- **Three screens** (14.4), reachable from a simple switcher at the top of the file that is clearly not part of the design.
- All interface text **in Simplified Chinese**, using the terms of section 12.3 and the sample content of 14.5 exactly, so the owner compares design and not wording.
- Real HTML controls and real text, not pictures of them. Interaction can be minimal (switching screens, expanding one option), but hover and keyboard-focus styles must be present.
- A short note at the bottom of the file, in Chinese, at most 200 characters: what you were going for.

### 14.3 Constraints

- Usable at 1366 × 768 and at 1920 × 1080 without horizontal scrolling. Phones are out of scope.
- Body text for reading must be comfortable for long Chinese passages: sensible line length and line height, no italics for Chinese.
- Text contrast meets WCAG AA. The three node states, the pin and the "surprise" mark must be distinguishable without relying on colour alone.
- Keyboard focus is clearly visible on every control.
- One theme is enough. A second (dark or light) is welcome but will not be scored.
- Nothing borrowed: no logos, illustrations, icons or layouts lifted from an existing product. Simple original marks or plain text labels are fine.
- No invented features. Show what the screens below contain; do not add collaboration, chat, AI avatars, word-count goals or dashboards.
- The product name is 墨台 (Inkstage). No slogan is needed.

### 14.4 The three screens

**Screen 1 — 脉络, at rest.** The outline of the sample project with:
- the tree of 14.5, with the second-level nodes under 「第二卷」 visible, showing every node's state and the pins;
- the node 「灯灭之夜」 selected, its body and purpose readable and visibly editable, its cards listed, and a "saved" indication;
- the two unplaced fragments;
- a way to reach cards, the idea pool, project settings and import/export, and outside the project the model keys, usage and account;
- one help run in progress somewhere visible (「推演检查」, running);
- the stretch from 「灯灭之夜」 to 「旧账本」 is where the author is stuck: the node 「？怎么查到船上」 between them is `待定`.

**Screen 2 — 脉络, choosing a way through.** The same outline after the author asked 「接续」 for the stretch between 「灯灭之夜」 and 「旧账本」:
- it is clear which stretch the help is about;
- the three options of 14.5 are comparable at a glance (title, expected or surprise, how many nodes, the one-line reason);
- option B is open in full: its proposed nodes and all six reasons, with its non-empty 「有冲突」 impossible to miss;
- option B is being prepared for adoption: its nodes are editable, one has been edited by the author, and the button that writes it into the outline is present with its neighbours (send to idea pool, dismiss);
- the run's cost reads 「已知费用 $0.0412，另有 1 次调用费用未知」;
- the outline is still visible or one obvious step away.

**Screen 3 — 第一次使用：添加模型密钥.** Step 2 of three in first-run setup:
- progress through the three steps (账号 · 模型密钥 · 第一个项目), the first done;
- a choice of provider preset, a field for the key (already filled, masked), the two models (快档 and 强档) filled from the preset and editable;
- the state **after a failed test**: the message 「这把密钥没有通过验证：服务方回答"密钥无效"。请检查是否复制完整。」 shown where the author will see it, with the form still filled;
- the note 「密钥加密后保存在这台电脑上。主密钥文件丢失时，只需要把模型密钥重新填一遍，稿子不受影响。」;
- 「测试」(with the hint 「会产生一次很小的计费调用」), 「保存并继续」 and 「先跳过」.

### 14.5 Sample content (invented; use as written)

Project: **《雾港灯》** — 悬疑，长篇。主题一句话：一座灯塔熄灭的那一夜，港里每个人都少说了一句话。

Cards: 林晚舟（人物，灯塔看守人的女儿）· 老秦（人物，渡船船老大）· 何医生（人物，港上唯一的大夫）· 雾港灯塔（地点）· 潮信会（势力，船户的互助会）· 旧账本（器物）

Outline (状态 in brackets; ★ = 必须到达):

- 第一卷 归港 〔已定〕
  - 晚舟回到雾港 〔已定〕
  - 父亲的葬礼上没有人提那一夜 〔已定〕
- 第二卷 灯灭 〔初步〕
  - 灯灭之夜 ★〔已定〕
  - ？怎么查到船上 〔待定〕
  - 旧账本 ★〔初步〕
  - 何医生改口 〔初步〕
- 第三卷 潮信 〔初步〕
  - 潮信会的规矩 〔初步〕
  - ？谁先开口 〔待定〕
  - 灯重新亮起 ★〔初步〕

Unplaced: 「老秦在雾里唱的那支船歌」〔初步〕；「晚舟小时候数过的台阶：一百零七级」〔初步〕

Selected node 「灯灭之夜」:
- 内容：十一月初九，大雾。灯塔在子时前后熄了约莫一刻钟。那一刻钟里有一条渡船离港，没有登记。第二天清早，看守人被发现倒在塔底，身上没有伤。港里人都说是年纪到了。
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
- 节点：「潮信会的人上门，说看守人还欠着半年的渡资」；「晚舟不信父亲会欠钱，要求看账」；「会里规矩：账只能在船上对，她只好跟船出港」 ← 作者已把第三个节点改成「会里规矩：账不出船。她只好跟船出港，这是她第一次在夜里离岸」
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

### 14.6 What the owner will compare

The designers should know how their work will be judged; the owner should use this list when looking at the three files.

1. **坐得住吗？** 盯着这一屏看一个小时，眼睛和心情怎么样。
2. **我在哪？** 一眼能不能看出自己在脉络的哪一段，哪些已定、哪些待定、哪些必须到达。
3. **卡在哪？** 那个"想不通"的地方够不够显眼，又不吵。
4. **方案好比吗？** 三个方案放在一起，能不能很快看出区别；打开一个之后，"凭什么站得住"和"有冲突"读起来顺不顺。
5. **敢点"采纳"吗？** 写进脉络之前，能不能看清楚将要写进去的是什么，改起来方不方便。
6. **正文读着舒服吗？** 长段中文的字号、行距、每行字数。
7. **第一次用会不会慌？** 填密钥那一屏，出错的时候知不知道该怎么办。
8. **像不像我的书桌？** 整体气质是不是自己愿意天天打开的。
9. **小屏幕挤不挤？** 在笔记本上（1366 × 768）还能不能用。

The owner may pick one direction whole, or name parts ("A 的脉络，C 的方案对比"). The choice is recorded in the task file for F2, which turns it into the token set and the component skin.

## 15. Decisions for the owner

1. **Extension points step 1: now or later?** Recommended: later, with the two seams in the shell now (section 10). This changes one sentence of the approved `extension-points.md` and the backlog entry.
2. **A Windows package beside Docker** (9.3). Recommended: yes; without it the only user has no way to start the program. It adds a line to the "Deploy" row of `AGENTS.md`.
3. **Where local data lives** (9.2). Recommended: the per-user application folder, with *Back up* writing to a folder of the owner's choice; not Documents.
4. **Code signing** for the Windows package costs money each year. Recommended: not now; accept the Windows warning while the owner is the only user.
5. **The Chinese terms** in 12.3, especially the tool names.
6. **The visual direction**, after the three mockups arrive.

## 16. Follow-ups (not in this design)

- Revisions for ideas, rules and the settings document (6.7).
- Search inside node bodies (11.4).
- Progress over SSE for runs (6.8).
- Undo of an adoption as one act (backlog, Task 013 review), which the trash does not cover.
- Merging a bundle into an existing project (backlog).
- A CLI command to clear a login lock (backlog) and a restore command for backups (9.6).
- The playground as a screen, if the scene-cost measurement wants it.
- The scene workbench design, which uses sections 4.9 and 6.
