# Extension points — design

> 中文摘要：墨台分成两部分。**这个仓库（AGPL）是个人版**：一个人在自己的电脑上，用自己的模型密钥，把小说从想法写到成书；它有什么、怎么不用登录就能打开、多账号怎么拿出去，都写在 [`personal-edition.md`](personal-edition.md)。**官方网页版**在私有仓库里做，跑的是同一套核心，再加上不放进个人版的功能，作为"扩展"装到核心上。
>
> 归扩展的：多人账号与团队、多位 AI 审稿、AI 自动查漏洞、AI 剧组、学习文风与偏好、作品翻译、进阶剧本改编、分镜、图像、漫画、有声、视频，以及网页版自己的收费和运营。留在个人版的：已经在这里的写作功能（含逐场剧本改编与导出、大纲推演检查），以及以后要做的手动故事账本和引导。
>
> 本文只规定核心一侧的接口和边界：扩展怎么被加载，后端能接在哪里，前端页面怎么接进来，必须遵守哪些规则，核心和扩展的版本怎么对应。网页版怎么收费不在这个仓库里。核心永远不依赖扩展。

Status: **revised on 2026-12-14**, and amended the same day by [`personal-edition.md`](personal-edition.md) after the owner redrew the line a second time. Where the two differ, that document decides; the sections it changes are marked. Author: architect. Step 1 of section 8 is cut into tasks in section 14.

## 1. Two parts

| | Where | Licence | Runs on |
| --- | --- | --- | --- |
| **Core** — the personal edition: one author, their own computer, their own model keys | this repository | AGPL-3.0 | the desktop package, a server the author runs for themselves, and underneath the official web edition |
| **Extensions** — accounts for many people, work the AI does as a crew or automatically, media production, and what running a service needs | a separate private repository | not open | the official web edition only |

**What the personal edition has** is the list in `personal-edition.md` section 1, and only there.

**The rule that decides where new work goes.** What one author does by hand, and single-question help in the tool families the core already has, is core. Work that the AI does as a crew or automatically (checking, reviewing, performing, learning, translating, producing pictures and sound), anything about more than one person, and anything that exists only because a service is run, is an extension.

**What is true of this repository, and the README may say:**

1. With no extension installed it takes an author from an idea to an exported book, on their own machine, with their own keys. Nothing in it is a stub that only an extension fills in. It mentions the web edition on one page and nowhere else (`personal-edition.md` section 6).
2. What is in this repository is AGPL and is not locked: no core route, screen or tool checks a feature state, a plan or a balance (section 5).

Nothing is said here about what the web edition charges for. Plans are plans; a piece of work may be placed on either side until it is merged, and code that a task moves out stays in this repository's history under its licence.

**Licence.** `personal-edition.md` section 7.

### 1.1 Where postponed and unbuilt work goes

| Work | Side | Why |
| --- | --- | --- |
| Story ledger tables and manual entry: `facts`, `scene_refs`, `knowledge_events`, `threads`; the knowledge table, debts and stale references as queries (`story-layer.md` D3, D4) | **core** | Owner's decision. The author records; the lists are deterministic queries over what was recorded |
| Extraction: a model proposes a scene's bookkeeping (`story-layer.md` section 6, step 2) | extension | It is the automatic half of the ledger. It writes proposals into the core's tables through a core service that is designed with the ledger |
| Automatic checks of text against the ledger and cards (over-knowledge, motive, lies, twist re-reading) | extension | Owner's decision |
| `outline-and-assist.md` step 6: `guide` | **core** | One question at a time on the outline, the same family as the tools already merged, and the way in for an author who starts from nothing |
| Step 7, model layer: router `avoid` | **core** | Routing lives only in `app/ai/`. Built when the first reviewer needs it |
| Step 7, tools: `review_logic`, `review_period`, reconcile, `verify_idea` | extension | AI review of written text, with an independent second reviewer. `stress_test`, which is merged, stays core |
| Step 8, model layer: `web_search` on a request, the `search` usage unit, citations | **core** | Model layer and metering |
| Step 8, tool: `verify_online` | extension | It verifies the findings of the reviewers above |
| The crew on the scene workbench: actors, director (`story-layer.md` section 5, `scene-workbench.md` D1) | extension | Many calls per scene, working for the author. The single writer that is merged stays core and is enough to write with. Not named by the owner: see section 9 |
| The review panel on the scene workbench | extension | Owner's decision |
| Style samples the author pastes (merged) | **core** | Merged |
| Learning style and preference notes from the author's edits | extension | Owner's decision |
| Translation of a work; storyboard, image, comic, audio, video | extension | Owner's decision |
| Organisations and teams | extension, on a design in this repository | Section 6 |
| Accounts for several people: registration, email sign-in, roles and permissions, account management, audit queries | extension | `personal-edition.md` section 3. The core keeps one owner and asks only who the current user is |
| Admin console API, API tokens | extension | They are account management; not built here |
| Screenplay as merged: adaptation scene by scene, versions, export | **core** | Owner's decision; `personal-edition.md` section 5 |
| Advanced screenplay work: adaptation across scenes, episodes, pacing, consistency over a script | extension | Owner's decision. It reads and writes the core's screenplay data |

When a row says "core" for a model-layer change and "extension" for the tool, the extension still calls the model only through `app/ai/` (section 10).

## 2. Loading

- An extension is a Python package installed beside the server by the **server operator**. It is found through the entry-point group `inkstage.extensions`; each entry point returns one `Extension` object. There is no upload, marketplace or runtime install, and no setting in the database can load code.
- The core **never imports an extension**, and its ordinary suite runs with none installed. A separate CI check installs a sample distribution (section 13).
- At startup the server logs the name and version of every loaded extension. The server **refuses to start** when an extension's `api` differs from the core's (section 13), when names are duplicated or have overlapping table prefixes (for example `a` and `a_b`), or when a check below fails. An extension that fails at start never leaves the server running half-extended.
- `GET /api/extensions` returns, to any signed-in user, each extension's name, its feature names and `stores_project_data` (no secrets, no versions).
- An extension runs in the server process with the server's full trust. The rules in section 7 are obligations on the extension's code, checked by its own review and tests; the core cannot enforce them by sandboxing.

```python
EXTENSION_API = 2                  # the core's number; section 13

class Extension(Protocol):
    name: str                      # [a-z][a-z0-9_]*, unique
    version: str
    api: int                       # the EXTENSION_API it was built for
    stores_project_data: bool      # section 11
    def routers(self) -> list[APIRouter]: ...             # mounted under /api/x/{name}/
    def features(self) -> frozenset[str]: ...             # short names; section 5
    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]: ...
    def messages(self) -> Mapping[str, Mapping[str, str]]: ...  # locale -> code -> text
    def migrations(self) -> Path | None: ...              # its own Alembic directory
    def identity(self) -> Identity | None: ...             # optional sign-in and sessions
    async def startup(self, core: Core) -> None: ...      # section 10
    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]: ...                              # section 11
```

Checked by the loader:

- **Business routes** are mounted only under `/api/x/{name}/`. They require a current user and run the core origin check and the selected identity's request checks, including any forced-password-change check.
- **Tables** are mapped on the core's `Base`, so the ownership guards see them, and are named `x_{name}_…`. After loading, every mapped table is either a core table or carries the prefix of a loaded extension.
- **Migrations.** An extension's tables are migrated by its own Alembic directory with its own version table, `alembic_version_x_{name}`, after the core's. The core's Alembic environment ignores tables named `x_…`, so `alembic check` for the core gives the same answer with or without extensions. The launcher runs the core's upgrade and then each loaded extension's. An extension never alters a core table. As for the core, a downgrade is not supported.
- **Messages.** Error codes of an extension start with `x.{name}.`. `messages()` must give the same keys for `en` and `zh-CN`, all with that prefix; they are merged into the server's messages at startup.

An extension's routes act for the signed-in user on that user's own data. Roles and permissions are not a core concept (`personal-edition.md` section 3): an extension that has management routes brings its own rules for them.

**Identity.** At most one extension returns an `Identity` from `identity()`. All others return `None`. The provider handles sign-in and sessions and supplies any identity-specific request checks through the interface in [Personal edition](personal-edition.md#31-the-one-question). Its HTTP routes replace the default identity's routes and may use `/api/auth/…`, `/api/local/…`, `/api/me` and `/api/setup`. Core Host, Origin and fetch-metadata checks apply before routing, including to the identity routes. The caller supplies `request.state.read_session`; `current_user` must leave it read-only. An identity supporting ticketed browser downloads sets `request.state.login_session_id` to the authenticated cookie's session UUID. The application commits and closes the shared read session. The core reserves `GET /api/current-user` for the web shell. It returns `id`, `display_name` and `locale` through the selected identity, subject to its request checks.

## 3. Who pays for a call (`Payer`)

Not built. Designed here, built when work on the hosted service starts (section 8, step 3). It joins the `Extension` protocol then, with a new `EXTENSION_API` number.

Today every model call is paid with one of the user's own credentials. A payer is another source of credentials and a place to account for what was spent.

- The core has one built-in payer, `own_keys`, with today's behaviour unchanged.
- The **payer of an action is chosen when the action starts and never changes** during it. There is no failover from one payer to another in the middle of an action. `actions` gains a `payer` column (text, default `own_keys`).
- Which payer an action uses: the user's stored preference among the payers available to them; the request may name one explicitly. If the chosen payer refuses (for example no balance), the action fails with that payer's error; the core does not fall back silently, because that would spend the user's own key without their choosing it.

```python
class Payer(Protocol):
    id: str
    async def available(self, user: UUID) -> bool: ...
    async def open(self, user: UUID, action_id: UUID, estimate: Estimate) -> None: ...
        # may refuse with an AppError (e.g. insufficient balance). Called before the first model call.
    async def pairs(self, user: UUID, capability: Capability, tier: Tier, role: str | None) -> list[Pair]: ...
    async def credential(self, user: UUID, pair: Pair) -> ProviderCredential | Unavailable: ...
    async def spent(self, user: UUID, action_id: UUID, events: list[UsageEvent]) -> None: ...
        # called after each model call's usage is recorded by the core
    async def close(self, user: UUID, action_id: UUID, outcome: ActionOutcome) -> None: ...
        # called once, also for failed and interrupted actions (by the reaper)
```

Rules, which the core's side of the interface must honour whatever a payer does:

- The router, adapters, retry rules, IP pinning and metering stay in the core and are the same for every payer (`AGENTS.md` rule 2). A payer supplies credentials; it never makes a provider call itself.
- **A payer never receives prompt or response text.** It receives the estimate (token and unit counts) and usage events (counts and cost).
- The core always writes its own usage records, for every payer, in nano-USD at the catalogue price, with unknown cost kept as unknown. What a payer charges its user is the payer's own ledger and is never written into core usage tables.
- A credential returned by a payer is used for that call only and is never stored, logged or returned by any API.
- `Estimate` is an upper bound from `max_tokens` and the context size, labelled approximate. The core computes it; it is also what the UI shows before an action starts.
- `close` is called exactly once for every action that `open` accepted, also when the server restarts in the middle of one.

A deployment's payer may declare that `own_keys` is not offered there. The core then leaves out the key screens and routes; this is settled when the payer is built.

To re-check against the router when this is cut: the router has since gained per-credential spending caps, the pending-call record written before a request is sent, and estimates for scene writing. The protocol above predates them.

## 4. Output modules

`AGENTS.md` rule 10 requires each output to be a module that declares its inputs, the capability it needs and the format it produces. The core's registry (`app/outputs/`, described in `text-outputs.md` section 8) holds the two core modules, `novel` and `screenplay`, and is closed: its ids, inputs and file formats are fixed lists in the contract.

**No extension registers an output module in step 1**, and `Extension` has no method for it. The advanced screenplay work and the storyboard are the first that may need one, or a way to register a scene tool with the shared run engine; both are designed with them (`personal-edition.md` section 5). The first modules an extension brings (review, then storyboard) keep their own tables and routes and read the story through the core services of section 10. Whether a media module should also appear in the core's output registry, and what the contract then needs, is decided with the first media module, from what it actually reads. Until then:

- A module's model calls go through `app/ai/` with a call context like any other action.
- Capabilities beyond text (image, speech, video) are added to the core's model layer when the first module needs them; the adapter and the metering unit are core, the module is not.
- `OutputInfo.feature` stays `None` for every core module.

## 5. Features

A **feature** is a named piece of an extension whose use the extension may limit. The core carries the vocabulary and one read endpoint, so that the shell can treat every extension alike. It carries nothing else: how a feature becomes limited or unlimited is entirely inside the extension and is not described in this repository.

```python
type FeatureState = Allowed | Trial | Locked
# Trial: remaining (int), limits (small JSON object the module interprets, or None)
# Locked: reason (a short code)
```

- Feature names are published as `{extension}.{feature}`.
- `GET /api/features` returns the state of every registered feature for the current user. It calls `feature_states` of each extension. If an extension raises, its features are reported `locked` with reason `unavailable` and the error class is logged.
- An extension refuses a limited use with the core's error `feature.locked` (403, `params: {feature, reason}`), raised through one core helper so that the shape is the same everywhere.
- **The core registers no feature names and never asks for a feature state on its own behalf.** This is how promise 2 of section 1 is kept. Tests assert it on both sides: no core route depends on the features module, and no core navigation entry names a feature.
- The states exist so that the shell can treat every extension alike and so that a later plan can differ from another. An extension may report every feature `allowed` and limit use in some other way of its own, for example by what a call costs.
- **A state limits starting new work, never reading.** What a user has already produced stays readable and exportable in every state. An extension's read and export routes do not check feature states (section 7, rule 7).

Changed from the 2026-12-11 version: the core no longer defines `consume`, and no longer checks a feature before an extension's action. Both the module that is limited and the code that counts its uses live in the extension, so an interface between them in the core served nobody. What the core needs from them is the obligation in section 7, rule 8.

## 6. Organisations — not an extension point yet

Teams need projects that several accounts can open. That changes who owns a row, which is `AGENTS.md` rule 3 and the centre of the isolation design. It is **not** to be added by an extension reaching around the ownership rules. It needs its own design in this repository (an organisation as an owner in its own right, explicit membership, and the isolation suite extended to cover it) before any code. Until then extensions must not share one user's creative content with another account by any means.

Owner's decision, 2026-12-13: organisations are not built now, and nothing in ownership or metering is changed in preparation for them. Owner's decision, 2026-12-14: team features, when built, are offered through an extension; the ownership design they need still belongs here.

## 7. Rules every extension must follow

1. `AGENTS.md` applies in full: no content in logs, all model calls through `app/ai/`, error envelope, locales, soft deletion, integer money, append-only tables by the core's one mechanism.
2. Every extension table that holds user data uses `OwnedMixin` and the core's repositories, with composite foreign keys to the core tables it points at. The isolation suite and the route-completeness test run in the extension's CI with the extension installed, and must pass with its routes and tables included (section 13).
3. An extension adds no way for any account, including the operator's, to read another user's creative content.
4. An extension never writes to a core table except through the core's services, and never alters one.
5. Business routes are mounted only under `/api/x/{name}/`. Only the selected identity supplies routes in the identity paths reserved in section 2. An extension adds no middleware and never wraps or intercepts a core route.
6. A payer follows section 3.
7. **Reading and exporting what a user has made is never limited.** No feature state, and nothing else an extension decides, stops a user from reading or exporting results they already have.
8. **Whatever an extension counts or charges is reserved before the work starts and settled on what actually happened**: a counted use is confirmed only when the user got a result they can read, and released otherwise; an amount is settled at the recorded usage. The check and the reservation happen in one transaction under a lock on that user, so concurrent requests cannot reserve the same use twice. `startup` settles, by the same test, reservations whose work is no longer running.
9. An extension starts no background task of its own and calls no provider of its own (section 10).

## 8. Build order

1. **Loader and surface.** Sections 2, 5, 10, 11, 12 and 13, as tasks E1–E3 of section 14. E1 is merged.
2. **Clearing the boundary**: tasks P1–P5 of `personal-edition.md` section 8 (the identity interface, opening without sign-in, removing roles and account management, the page about the web edition, one migration baseline).
3. **Payer** — refactor the router's credential selection behind `Payer`, with `own_keys` as the only payer and no behaviour change; `actions.payer`; `Estimate`. Needed before the web edition can serve anyone. Architect final review (model layer).
4. **What the first extensions ask of the core**: the router's `avoid`; a slot on the scene screen; the registries of section 4 when a module needs them.
5. **Organisations** — design first (section 6).

The ledger and `guide` are core work and follow their own designs, not this order.

## 9. Decisions

**By the owner, 2026-12-14, second round** (recorded in `personal-edition.md`; where it differs from the list below, it decides):

- This repository is the personal edition: one person, their own computer, their own keys. Accounts for several people and teams belong to the web edition.
- Earlier wording is not binding, since there are no users; new wording must be true.
- The screenplay as merged stays here. Advanced screenplay work, storyboard and the media after it are extensions.
- The core stays AGPL.

**By the owner, 2026-12-14, first round:**

- Everything merged stays in the core, under the AGPL, and is never locked on the desktop package or a self-hosted server. No code moves and history is not rewritten.
- The manual story ledger will be built in the core.
- Automatic checking, review by several AI reviewers, learning style and preferences, translation, every media output, credits, membership and payment, teams and the hosted operator's console are extensions.
- Extensions are offered only on the official hosted service. The desktop package and the self-hosted open edition stay free and do not contain them.
- The first extension is the review of written text.

**By the owner, 2026-12-11**, still standing: the open edition stays AGPL; prompts and genre lists **of core tools** stay in the core.

**By the architect, here**, for work the owner did not name one by one. Each follows the rule of section 1; the owner can move any of them, and moving one to the core later is always possible:

- The AI crew (actors, director) is an extension, together with the review panel.
- `guide` is core.
- `verify_idea` and `verify_online` go with the reviewers; the model-layer parts of steps 7 and 8 are core.
- Extraction is an extension; the ledger it fills is core.
- Extensions keep their own prompts (section 10).
- The core defines no interface for counting uses (section 5), and no output-module registration for extensions yet (section 4).
- Extension screens are compiled into the hosted build from a folder that is empty here (section 12).
- Second round: one owner behind one identity interface, isolation kept whole; opening without sign-in and what protects it; one migration baseline, once, before release; one page about the web edition (`personal-edition.md` sections 2, 3, 4 and 6).

## 10. What an extension builds on

`startup(core)` is called once, after the core's own recovery of interrupted work and before the server accepts requests. `Core` gives the objects core routes already use: the read and write session factories, the model router (and through it metering), the runner and the settings. In `startup` an extension settles what a crash left open in its own tables: runs still marked running, and reservations (section 7, rule 8).

**Background work.** A multi-call action of an extension runs on the core's runner (`app/services/runner.py`), exactly as the core's assist runs do: `POST` stores a run row and returns `202`, `spawn` runs the coroutine, the coroutine opens short transactions for status and results and holds none across a provider call. Stop, cancel and orderly shutdown are the runner's. An extension creates no `asyncio` task of its own.

**Progress.** The core's long actions are polled today, with progress kept in the runner. An extension does the same. When the core moves progress to SSE it will be one mechanism for both; an extension does not open an event stream of its own before that.

**Model calls.** Only through the router in `app/ai/`, inside an action opened with the core's metering, with a call context naming the user, the action, the project and a role. An extension's roles are named `x.{name}.…`; a role the catalogue does not map falls back to the tier, and the operator maps it in `config/models.yaml` like any other. The provider-SDK import ban applies to an extension's code unchanged. Failover, the rule against sending a billed request twice, spending caps and usage records are the core's and cannot be configured by an extension.

**Prompts.** An extension keeps its prompts in its own package, as versioned files in the format the core uses (a `version:` header line), reads them with its own loader, and records on each run the versions it used. The core's prompt directory is for core tools only.

**Reading the story.** An extension reads projects, scenes, versions, cards and outline through the core's repositories and services, scoped to the signed-in owner. These modules can change with any core commit, which is why an extension is pinned to one core commit and runs the core's suite against it (section 13).

- `app.services.scene_context.read_scene_context` assembles the caller's selected blocks in its read transaction with owner scoping, the core limits and cut order, a size preview and a text-free manifest with optional reference labels.
- `app.services.scene_versions.save_scene_draft_version` checks the draft revision in the caller's owner-scoped write transaction and saves its version, reusing the existing version when the draft is unchanged.

## 11. Projects: deletion, export, import

**Deletion.** A project is soft-deleted and its rows stay (`AGENTS.md` rule 9). An extension's rows under it stay too. They are reached through the core's project scoping, so they read as missing while the project is deleted and return when it is restored; an extension writes no deletion logic for them. For work in progress, the core's project deletion calls `interrupt_project` of each extension in the deleting transaction: the extension marks its running runs of that project as interrupted and returns their ids, and the core stops them on the runner, as it does for assist runs.

The lock order for `interrupt_project` is the project row first, then rows in the extension's own tables. The core already holds the project row lock when it calls the hook. Any extension transaction that needs both locks takes them in the same order.

**Erasure.** Where an extension stores text derived from the author's work (findings that quote a scene, a translation), it offers erasure of that text in the way the core does for runs and versions: the content is wiped and the row stays.

**The project bundle is the core's format and carries core data only.** Format version 3 is unchanged. An extension's results are not written into a bundle and a bundle is never refused or altered because an extension is installed, so a bundle made on any edition imports on any edition.

- An extension that keeps results per project sets `stores_project_data` and offers its own export of them, in a form a person can read without the extension (rule 7).
- When any loaded extension sets it, the core's transfer screen adds one fixed sentence: results made by add-on features are not in the project file and are exported from their own screens.
- A project imported from a bundle starts with no extension data. The original project keeps its own.

Carrying extension data inside the bundle (an `extensions` map, a new format version, and the question of what an edition without the extension does with it) is left until a module's results are something an author needs to move between projects. Deciding it now would be guessing.

## 12. Frontend

An extension's screens are **compiled into the web app at build time, from a folder that is empty in this repository.** There is no runtime loading of script.

- `web/src/extensions/` holds one README here. Everything else under it is git-ignored, and a core test fails if anything else is tracked there.
- A build that includes an extension is made outside this repository: check out the core at the pinned commit, copy the extension's web folder to `web/src/extensions/{name}/`, and run the core's ordinary commands (`lint`, `type-check`, `test`, `build`). The extension's code is then checked by the same TypeScript settings, ESLint rules and locale tests as a core feature. The core's own builds, the Windows package included, check out this repository only and so contain no extension code.
- **Registration.** `register-features.ts` also globs `./extensions/*/**/*.route.tsx`. An extension registers routes, navigation entries and header actions through the shell's existing registries. Its routes live under `/p/:project/x/{name}/…` and `/me/x/{name}/…`.
- **Copy.** Its locale files are `extensions/{name}/locales/{en,zh-CN}/x-{name}*.json`, loaded by the same glob mechanism as core namespaces and held to the same rule: every key in both languages.
- **Imports.** An extension imports from `api`, `shell` and `shared`, like a feature, and never from `features/`. Nothing in the core imports from `extensions/`. ESLint enforces both.
- **Typed API.** The extension generates the types of its own routes from the server with the extension installed, keeps them in its folder, and gets a client for them from a factory in `api/` that shares the core client's sign-in, error and locale handling. The core's `openapi.json` and `schema.d.ts` are generated with no extension installed.
- **Features hook.** `useFeatures()` reads `GET /api/features` once per session, and only when a registered navigation entry or route names a feature. The core registers none, so the public build still makes no request.
- **Navigation.** An entry that names a feature is shown when the server reports that feature in any state, `locked` included, and hidden when the server does not know it. This replaces today's rule of hiding locked entries, which would hide results the user is entitled to read (section 5).
- **Inside core screens.** Step 1 gives an extension its own pages, navigation entries and header actions. A place inside a core screen (for example beside a scene's text) is added to the shell as one named registry at a time, when a module's design asks for it. A core screen renders nothing where no extension has registered.

Considered and not taken: loading an extension's script at run time from the server (two copies of React to reconcile, a content-security policy to loosen, no shared type check, and a path by which a database or server setting loads code); publishing the core web app as a library that the extension builds against (it would turn the shell's internals into a public API to keep stable). Copying into the tree costs one copy step and gives one build, one type check and one set of rules.

## 13. Versions and tests

- **One number.** The core holds `EXTENSION_API`, an integer raised whenever the `Extension` protocol or a rule the loader checks changes incompatibly. An extension states the number it was built for; a mismatch stops the server at start. API 2 adds `identity()` and rejects overlapping table prefixes.
- **One pin.** Everything else an extension uses is internal to the core (section 10). So an extension's repository pins **one core commit**, builds and tests against exactly that commit, and the hosted service deploys the pair. Moving the pin is a change like any other in that repository, with the suites below run on it.
- **Database.** On upgrade the core's migrations run first, then each extension's. When an extension moves its pin, its CI upgrades a database that already holds extension rows from the old core commit to the new one and checks that the rows and their foreign keys are intact.
- **The core's suites with an extension installed.** The isolation registry and the route allow-list are built from the core's entries plus entries contributed through the entry-point group `inkstage.extension_tests`. With none installed that group is empty and the core's CI is unchanged. With an extension installed, the generic tests cover its tables and routes with no copy of them in the extension: every owned model is registered, every route is exercised or allow-listed, cross-owner reads answer 404, owned foreign keys are composite, append-only triggers match the model metadata, and the SQL guards hold.
- A sample extension under `server/tests/` exercises the loader, the checks of section 2 and the contribution path. It is loaded by the tests through the loader's own entry; it is not installed and not shipped.
- On SQLite and PostgreSQL, CI also installs a minimal sample wheel with both entry points into a temporary directory and reruns the affected core tests and isolation checks.

## 14. Step 1 as tasks

Three tasks. E2 and E3 each depend only on E1 and can run side by side. The coordinator writes the task files. E1 and E2 get an architect final review: the first is the first PR of a new layer, the second changes migrations and the isolation suite. E3 is reviewed by the coordinator alone.

### E1 — Loader and surface (backend)

Scope: a package `app/extensions/` with the protocol, `EXTENSION_API`, `FeatureState`, entry-point discovery and the checks of section 2 for names, routes and messages; mounting under `/api/x/{name}/`; merging messages; `startup(core)` called after the core's recovery; `GET /api/extensions`; `GET /api/features`; the error `feature.locked` with its helper and both locale entries; the sample extension under `server/tests/` with one route that touches no table and one feature.

Tests: no extension gives two empty answers and an unchanged route list; the sample is listed, its route answers under the prefix and is refused without sign-in; a wrong `api`, a duplicate name, a route outside the prefix, a message without the prefix or missing in one language each stop the start with a clear error; a raising `feature_states` reports `locked / unavailable` and logs no content; `feature.locked` has the standard envelope in both languages; no core route depends on the features module.

Acceptance: the core's CI passes with no extension installed and no test skipped; OpenAPI exported for the web app is unchanged.

Out of scope: tables, migrations, the frontend, `Payer`, output modules.

### E2 — Extension data (backend)

Scope: the table-name check; the core's Alembic environment ignoring `x_…` tables; running an extension's migrations with its own version table from the CLI and from the launcher, after the core's; `inkstage.extension_tests` contributions to the isolation registry and the route allow-list; `interrupt_project` called from project deletion; `stores_project_data` in `GET /api/extensions`. The sample extension gains one owned project-child table with a route and a tiny run.

**Rebuilding a core table under an extension's rows.** An extension's tables point at core tables with composite foreign keys, and on SQLite a core migration that changes a table in batch mode recreates it. The guarantee is the core's: such a migration never loses, cascades away or orphans an extension's rows. Two rules make it hold. A foreign key from an extension table to a core table declares no `ON DELETE` or `ON UPDATE` action, which a metadata test checks for every loaded extension. And every core migration that rebuilds a table on SQLite does so with foreign-key checks deferred and a whole-database `foreign_key_check` before it commits, as migration `0023` already does; E2 moves that helper to the shared migration module so that later migrations use the one mechanism.

Tests: `alembic check` for the core passes with the sample loaded; the sample's migration creates its table on SQLite and PostgreSQL under its own version table and a second start changes nothing; the generic isolation, completeness, composite-key and guard tests pass with the sample's table and routes and **fail** when its registry entry is removed; an unprefixed table stops the start; deleting a project interrupts the sample's run, and its rows read as missing until the project is restored; exporting a project with sample rows gives a version 3 bundle without them, and that bundle imports; with sample rows pointing at a project, a batch rebuild of `projects` on SQLite leaves every sample row in place, still pointing at its parent, with `foreign_key_check` clean and the foreign key still refusing a wrong owner afterwards (the same test runs on PostgreSQL, where no table is recreated); a sample foreign key with a delete action fails the metadata test.

Acceptance: both databases green; the launcher's upgrade and backup paths behave as before with no extension.

Out of scope: any service for writing core tables from an extension; bundle changes.

Who keeps the guarantee afterwards: the core's CI, through the sample extension's test above, for every later migration that uses the shared helper; and the extension's own CI, which upgrades a database holding its rows across each move of its core pin (section 13).

### E3 — Extension screens (frontend)

Scope: `web/src/extensions/` with its README and ignore rule; the two globs (routes, locales) and the namespace rule; the ESLint boundaries; the client factory for an extension's own path types; `useFeatures()` reading the endpoint under the condition of section 12; the navigation rule; `feature.locked` in the shell's error handling; the sentence on the transfer screen; a sample overlay kept under the web tests and copied in by the tests that need it.

Tests: with the folder empty, no request to `/api/features`, no extension chunk in the build, and no core entry names a feature; nothing but the README is tracked under `extensions/`; with the sample overlay, its route renders, its entry shows for `allowed`, `trial` and `locked` and hides when the feature is unknown, its copy appears in both languages, and a missing key fails the locale test; an import from `features/` in the overlay and an import of `extensions/` from the core each fail lint; the transfer sentence appears only when the server reports stored project data.

Acceptance: `lint`, `type-check`, `test` and `smoke` pass with the folder empty; against a server without extensions the built app behaves as before.

Out of scope: any slot inside a core screen; any real extension screen.
