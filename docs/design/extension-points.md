# Extension points — design

> 中文摘要：墨台分成两部分。**这个仓库（AGPL）是个人版**：一个人在自己的电脑上，用自己的模型密钥写作；它有什么、怎么不用登录就能打开、多账号怎么拿出去，都写在 [`personal-edition.md`](personal-edition.md)。**官方网页版**在另一个不公开的仓库里做，跑的是同一套核心，多出来的部分作为"扩展"装到核心上。
>
> **所有者 2026-12-19 决定：不锁功能。**一位作者自己用得上的功能全部归核心：AI 审稿、按账本自动查漏洞、AI 剧组、学习文风与偏好、作品翻译、进阶剧本改编、分镜、图像、漫画、有声、视频，都用作者自己的模型密钥。归扩展的只剩：多人账号与团队、管理员与合规、网页版自己的计费和运营、给机构的授权校验。第 1 节和第 9 节已按此改写；接口本身（第 2、3、5、7、10–13 节）不变。
>
> 本文只规定核心一侧的接口和边界：扩展怎么被加载，后端能接在哪里，前端页面怎么接进来，必须遵守哪些规则，核心和扩展的版本怎么对应。网页版怎么收费不在这个仓库里。核心永远不依赖扩展。

Status: **revised on 2026-12-14**, and amended the same day by [`personal-edition.md`](personal-edition.md) after the owner redrew the line a second time. **Amended on 2026-12-19** by the owner's decision "no feature locks": sections 1 and 9 are rewritten, and sections 4, 8 and 10 carry a note where they named a writing feature as an extension. Where this document and `personal-edition.md` differ, that document decides. Author: architect. Step 1 of section 8 is cut into tasks in section 14.

## 1. Two parts

| | Where | Licence | Runs on |
| --- | --- | --- | --- |
| **Core** — the personal edition: one author, their own computer, their own model keys, and every feature one writer can use | this repository | AGPL-3.0 | the desktop package, a server the author runs for themselves, and underneath the official web edition |
| **Extensions** — what exists only because several people use one deployment, or because a service is run or a licence is sold: accounts for several people, teams, administration and compliance, the hosted service's billing and operation, licence checking | a separate repository that is not public | not open | the official web edition, and an organisation's own server under a commercial licence |

**What the personal edition has** is the list in `personal-edition.md` section 1, and only there.

**The rule that decides where new work goes** (owner, 2026-12-19). **Every feature one writer can use is core**, to be used with the writer's own model keys: writing by hand, single-question help, and equally the work the AI does as a crew or automatically (reviewing, checking, performing, learning, translating, producing pictures and sound). An extension holds only what one writer alone has no use for: anything about more than one person, and anything that exists only because a service is run or a licence is sold.

This replaces the rule of 2026-12-14, which placed crew and automatic work in extensions.

**What is true of this repository, and the README may say:**

1. With no extension installed it has every writing feature Inkstage has. Nothing in it is a stub that only an extension fills in. It mentions the web edition on one page and nowhere else (`personal-edition.md` section 6).
2. What is in this repository is AGPL and is not locked: no core route, screen or tool checks a feature state, a plan or a balance (section 5).
3. A feature is described as available only when it is merged and working. "Core" in the table below says where a feature is built, not that it exists.

What the web edition is paid for, in one sentence and without prices: its convenience and the AI usage it supplies, teams with administration and compliance, the commercial licence for an organisation's own server, and support. Nothing else is said here about how it charges.

**Licence.** `personal-edition.md` section 7.

### 1.1 Where postponed and unbuilt work goes

| Work | Side | Why |
| --- | --- | --- |
| Review of a scene's text by AI reviewers: the logic reviewer first, then the setting and period reviewer, an independent second reviewer with reconciliation, the director; the review panel on the scene workbench | **core** | Owner, 2026-12-19. Tasks 110 and 111 begin it |
| `outline-and-assist.md` step 7, tools: `review_logic`, `review_period`, reconcile, `verify_idea` | **core** | The same reviewers, for a pasted passage and for an idea. Designed with the scene review, so that there is one set of reviewers and prompts |
| Step 7, model layer: router `avoid` | **core** | Routing lives only in `app/ai/`. Task A1 (section 15); needed by the second reviewer |
| Step 8, model layer: `web_search` on a request, the `search` usage unit, citations | **core** | Model layer and metering |
| Step 8, tool: `verify_online` | **core** | It verifies the findings of the reviewers above |
| Story ledger tables and manual entry: `facts`, `scene_refs`, `knowledge_events`, `threads`; the knowledge table, debts and stale references as queries (`story-layer.md` D3, D4) | **core** | The author records; the lists are deterministic queries over what was recorded |
| Extraction: a model proposes a scene's bookkeeping (`story-layer.md` section 6, step 2) | **core** | The automatic half of the ledger; designed with it |
| Automatic checks of text against the ledger and cards (over-knowledge, motive, lies, twist re-reading) | **core** | Owner, 2026-12-19. After the ledger |
| `outline-and-assist.md` step 6: `guide` | **core** | The way in for an author who starts from nothing |
| The crew on the scene workbench: actors, director (`story-layer.md` section 5, `scene-workbench.md` D1) | **core** | Owner, 2026-12-19 |
| Style samples the author pastes (merged) | **core** | Merged |
| Learning style and preference notes from the author's edits | **core** | Owner, 2026-12-19 |
| Translation of a work | **core** | Owner, 2026-12-19 |
| Screenplay as merged: adaptation scene by scene, versions, export | **core** | Merged; `personal-edition.md` section 5 |
| Advanced screenplay work: adaptation across scenes, episodes, pacing, consistency over a script | **core** | Owner, 2026-12-19 |
| Storyboard, image, comic, audio, video, with the model-layer capabilities and metering units they need | **core** | Owner, 2026-12-19. Section 4 |
| Organisations and teams | extension, on a design in this repository | Section 6 |
| Accounts for several people: registration, email sign-in, roles and permissions, account management, audit queries | extension | `personal-edition.md` section 3. The core keeps one owner and asks only who the current user is |
| Administration and compliance on a deployment with several accounts | extension | It exists only where there are several accounts. Any reading of one account's work by another stays forbidden by `AGENTS.md` rule 4 and section 7, rule 3, until a task of its own changes those rules |
| Admin console API, API tokens | extension | They are account management; not built here |
| A payer other than the author's own keys, with whatever it charges in | extension | Section 3. It exists only because a service is run |
| Licence checking for an organisation's own server | extension | It exists only because a licence is sold. It limits what the extension itself brings; the core never asks it anything (section 5) |

Every row marked core calls the model only through `app/ai/`, with the author's own keys by default and through whichever payer the action was opened with (section 3). None of them asks for a feature state.

**What no longer follows from the earlier split.** Because these features are core, they are ordinary core code: core tables with core migrations and isolation entries, prompts in the core's prompt directory, messages in the core's locale files, screens under `web/src/features/`, and results that may travel in the project bundle when a design says so. Sections 10 to 12 describe what an extension does and now apply to account, team, billing and licence extensions only.

## 2. Loading

- An extension is a Python package installed beside the server by the **server operator**. It is found through the entry-point group `inkstage.extensions`; each entry point returns one `Extension` object. There is no upload, marketplace or runtime install, and no setting in the database can load code.
- The core **never imports an extension**, and its ordinary suite runs with none installed. A separate CI check installs a sample distribution (section 13).
- At startup the server logs the name and version of every loaded extension. The server **refuses to start** when an extension's `api` differs from the core's (section 13), when names are duplicated or have overlapping table prefixes (for example `a` and `a_b`), or when a check below fails. An extension that fails at start never leaves the server running half-extended.
- `GET /api/extensions` returns, to any signed-in user, each extension's name, its feature names and `stores_project_data` (no secrets, no versions).
- An extension runs in the server process with the server's full trust. The rules in section 7 are obligations on the extension's code, checked by its own review and tests; the core cannot enforce them by sandboxing.

```python
EXTENSION_API = 5                  # the core's number (section 13)

class Extension(Protocol):
    name: str                      # [a-z][a-z0-9_]*, unique
    version: str
    api: int                       # the EXTENSION_API it was built for
    stores_project_data: bool      # section 11
    def routers(self) -> list[APIRouter]: ...             # mounted under /api/x/{name}/
    def features(self) -> frozenset[str]: ...             # short names; section 5
    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]: ...
    def messages(self) -> Mapping[str, Mapping[str, str]]: ...  # locale -> code -> text
    def audit_actions(self) -> frozenset[str]: ...       # x.{name}.<action>
    def migrations(self) -> Path | None: ...              # its own Alembic directory
    def identity(self) -> Identity | None: ...             # optional sign-in and sessions
    def payers(self) -> Sequence[Payer]: ...              # section 3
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
- **Audit actions.** `audit_actions()` returns the full names registered for the extension, each starting with `x.{name}.` and fitting the 64-character audit action column. Use lowercase dot-separated names with digits and underscores after the first letter of each segment. Return an empty set if the extension writes no audit entries.

An extension's routes act for the signed-in user on that user's own data. Roles and permissions are not a core concept (`personal-edition.md` section 3): an extension that has management routes brings its own rules for them.

**Identity.** At most one extension returns an `Identity` from `identity()`. All others return `None`. The provider handles sign-in and sessions and supplies any identity-specific request checks through the interface in [Personal edition](personal-edition.md#31-the-one-question). Its HTTP routes replace the default identity's routes and may use `/api/auth/…`, `/api/local/…`, `/api/me` and `/api/setup`. Core Host, Origin and fetch-metadata checks apply before routing, including to the identity routes. The caller supplies `request.state.read_session`; `current_user` must leave it read-only. An identity supporting ticketed browser downloads sets `request.state.login_session_id` to the authenticated cookie's session UUID. The application commits and closes the shared read session. The core reserves `GET /api/current-user` for the web shell. It returns `id`, `display_name` and `locale` through the selected identity, subject to its request checks.

## 3. Who pays for a call (`Payer`)

> 中文摘要：付费方（payer）是密钥的另一个来源，也是记账的地方。核心自带的 `own_keys` 行为不变。操作开始时定下付费方，中途不换。核心在开始前算出预估：预期值和一个真正的上限；会预占的付费方按上限预占，核心在每次调用发出前再核对一次，超出上限的调用不会发出。付费方的记账与核心的记录写在同一个事务里，所以崩溃后不会多扣也不会漏结。付费方拿不到任何正文。部署可以不提供 `own_keys`，这时密钥相关的接口和页面都不存在。

Tasks Y1–Y3 of section 15 build it. Y1 adds `payers()` to `Extension` in API 3. API 5 passes an `Estimate` to payer hooks and adds billing certainty and the known cost to `CallRecord`.

A payer supplies credentials and accounts for what was spent. The core has one built-in payer, `own_keys`, which keeps the personal edition's routes, caps, budgets, metering, responses and screens. An extension may register additional payers.

### 3.1 Choosing a payer

- `actions` gains `payer` (text, not null, default `own_keys`). **It is set when the action is created and never changes.** There is no failover from one payer to another.
- A request that starts an action may name a payer. When it names none: the only payer available to the user; else `own_keys` if it is available; else the first registered one. The core stores no preference; the client remembers the choice.
- If the chosen payer refuses, the action is not created and the request fails with that payer's error. The core never falls back, because that would spend from a source the user did not choose.
- `GET /api/payers` lists the payers available to the current user: `id`, `unit`, `reserves`. The personal edition answers `own_keys` alone. This is a fact about the deployment, not a feature state; a payer's balance never appears in a core response.

### 3.2 The interface

```python
class Payer(Protocol):
    id: str                  # "x.{name}.{id}"; "own_keys" is the core's
    unit: str                # code of the unit it charges in; "usd" for own_keys
    reserves: bool           # opens with the ceiling and refuses what it cannot cover
    replaces_own_keys: bool  # section 3.7

    async def available(self, session, user: UUID) -> bool: ...
    async def slots(self, session, user: UUID) -> Sequence[Slot]: ...
    async def credential(self, user: UUID, slot: Slot, model: str) -> ProviderCredential | Unavailable: ...
    def quote(self, estimate: Estimate) -> Quote: ...
    async def open(self, session, user: UUID, action_id: UUID, estimate: Estimate) -> None: ...
    async def settled(self, session, user: UUID, action_id: UUID, call: CallRecord) -> None: ...
    async def close(self, session, user: UUID, action_id: UUID, outcome: ActionOutcome) -> None: ...
    async def amounts(self, session, user: UUID, action_ids: Sequence[UUID]) -> Mapping[UUID, Amount]: ...
```

- `Slot(ref, provider, tier_models)` is one place calls can be sent from. `ref` is a short label that is not a secret (at most 64 characters); it is stored on the call record. For `own_keys` a slot is a credential row and also carries its id.
- `Quote(unit, low, high, ceiling)` and `Amount(unit, value)` are decimal strings in the payer's unit. Either end of the expected range or the ceiling can be null when unavailable. `quote` is pure: no I/O.
- `CallRecord`: call id, attempt number, provider, model, slot `ref`, role, status, error class, usage counts per unit, the total cost when known, the sum of known lines, the call's ceiling, whether the attempt may have been billed, and whether reported usage went over the bound. Core costs use nano-USD at the catalogue price. A reserving payer's unknown-call count excludes refusals before work and cancellations known to be unsent. An attempt recovered after a crash may have reached the provider.
- `ActionOutcome`: final status, the known cost, and the number of calls whose cost is unknown.

**When each method is called, and inside which transaction:**

| Method | Called | Transaction |
| --- | --- | --- |
| `available`, `slots`, `amounts` | when listing payers, resolving a route, showing usage | the caller's read |
| `credential` | just before each attempt | none; it answers from memory |
| `open` | once, when the action is created | the one that inserts the action row |
| `settled` | once per call attempt that was dispatched | the one that writes the call record and removes the pending row, also when recovery settles an abandoned attempt |
| `close` | once, when the action ends | the one that sets the action's final status, also at start-up recovery |

Because the payer's rows and the core's rows commit together, an accepted `open` always has its action, every recorded attempt has been reported exactly once, and every ended action has been closed exactly once. A crash leaves either both sides or neither.

What a payer must do in return:

- In `open`, `settled` and `close` it uses only the session it is given, writes only its own tables, makes no network call and does not wait. A payer whose ledger lives elsewhere writes an outbox row here and sends it later.
- Only `open` may refuse, with an `AppError` under the extension's prefix. If `settled` or `close` raises, the core rolls back that payer's part alone (a savepoint), commits its own record, sets `actions.payer_error`, and logs the error class. The core does not replay the hooks.
- Recovery at start-up runs before `startup(core)`. A payer's methods must therefore work as soon as the extension is loaded.
- `open` takes whatever lock it needs on the user so that two requests cannot reserve the same balance (section 7, rule 8). The core inserts the action before calling `open` in the same transaction, and rolls back the insert if the payer refuses.

What the core guarantees whatever a payer does:

- The router, adapters, failover rules, address checks, the pending record and metering are the core's and are the same for every payer (`AGENTS.md` rule 2). A payer supplies credentials; it never calls a provider.
- **A payer never receives prompt or response text**, only the estimate and the call records.
- The core writes its own call and usage records for every payer, in nano-USD at the catalogue price, with unknown kept unknown. What a payer charges is the payer's ledger and never enters core tables.
- A credential from a payer is used for one attempt and is never stored, logged or returned. Its `base_url` passes the same checks as a user's (`AGENTS.md` rule 6).

**Reconciliation.** In an operator-initiated repair, take the owner and payer from the extension's own accounting records. Call `app.ai.metering.payer_errors(session, owner, payer)` to read ended actions with `payer_error` for that owner and payer. Each result has the action id, original ceiling, final outcome and the immutable call records including billing certainty, positive usage counts, and known cost. Compare call IDs and the final action state with the extension's ledger and apply any missing settlement or close in its own transaction. Use those identifiers to make the repair safe to repeat. The core keeps the error flag and does not alter the payer's ledger.

### 3.3 Routing under a payer

The router asks the action's payer for slots and builds candidate pairs from them with today's rules: a slot's own tier models first, then the catalogue's candidates for the role and tier (`models.yaml` stays the one source). Output limits, `needs_output_tokens`, the pending record and the failover rule are unchanged.

| | `own_keys` | another payer |
| --- | --- | --- |
| Monthly cap of a credential | checked before each call, as today | does not exist |
| A rejected key | the credential row becomes `invalid` | the payer sees the error class in `settled` |
| `model_calls.credential_id`, same in `model_call_pending` | set | null; `credential_ref` holds the slot's `ref` |
| A pair with no catalogue price for one of the four units | used; cost unknown | skipped when the payer reserves: no ceiling can be computed |
| A model whose billed output can exceed `max_tokens` (marked in `models.yaml`) | used | skipped when the payer reserves |
| A named credential and model (playground, key test) | allowed | refused |

Both tables get the constraint that one of `credential_id` and `credential_ref` is set.

### 3.4 Estimate

One entry for the core's operations and for an extension's:

```python
estimate(session, user, payer_id, calls: Sequence[PlannedCall]) -> Estimate
PlannedCall(capability, tier, role, input_bytes, messages, max_tokens, expected: Expected | None)
```

A caller that has built its requests uses `PlannedCall.of(tier, role, request, expected)`; an extension names its own capability, tier, role and output cap. `Estimate` holds, per call and in total, the token bounds and the ceiling in nano-USD, an expected range in nano-USD when measurements exist, and the candidate pairs it was computed for. It is what `quote` turns into the payer's unit, what `open` receives and what the screen shows before the action starts.

An extension uses `core.ai.estimate(...)` for a preview and `async with core.ai.open_action(owner, kind, payer_id, calls, project_id=...) as action` to execute. Its model calls use `CallContext(owner, action.id, project_id, role)`. A caller skipping or dispatching calls out of order supplies their zero-based `plan_index` so the guard can compare each with its planned input size. Leaving the block settles pending attempts and ends the action, including on failure or cancellation.

**The ceiling is a real upper bound, built from three facts and enforced by a fourth.**

1. **The calls are listed before the action starts.** The plan is fixed when the action is created.
2. **Input.** Tokens of a call are at most the UTF-8 bytes of everything sent (system, messages, the JSON schema) plus a fixed allowance per message for framing, set per adapter. This holds for byte-level tokenisers. The core cannot verify it for a model behind a compatible endpoint: the operator of a reserving payer vouches for each model it offers, and the rule on over-reporting below covers a wrong claim. Input is priced at the dearest input unit of the pair (cache write where the pair has it).
3. **Output.** At most `max_tokens`, lowered to the pair's output limit, at the output price.
4. **The guard.** A call's ceiling is the largest such amount over the candidate pairs. The action stores their sum and the input sizes of the planned calls. Before dispatch, the core locks the project (if any), then the action, and checks that the project is still live. In that transaction it verifies that the new attempt fits the planned input size, remaining call count and ceiling. The total includes settled known costs and ceilings held for pending and potentially billed attempts of unknown cost. For a partially known attempt the greater of the known cost and its ceiling is held. A guard refusal writes no pending attempt and the new request is never sent.

`actions.ceiling_nusd` is null for `own_keys`, and the guard does not run for it.

What can still break the bound, and what happens: a provider that reports more than facts 2 and 3 allow. The core records what was reported, marks the call record as over its ceiling, logs the ids, and the guard stops the action's later calls. The payer sees the real numbers and decides who bears the difference. A call whose usage is unknown is reported with no counts and with its ceiling; the payer decides what to charge.

**Expected value.** A range from the measured sizes of earlier calls of the same tool, as scene estimates do today. With no measurements there is none, and the screen shows the ceiling alone.

**Every operation that calls a model:**

| Operation | Calls | Input fixed | Output cap | Ceiling today |
| --- | --- | --- | --- | --- |
| Outline tools (`arrange`, `import_outline`, `free_question`, `bridge`, `justify`, `ground_emotion`, `enrich_cast`, `stress_test`, `flesh_out`) | 1 | when the run executes | the tool's `max_tokens` | **no**: see below |
| Scene approaches | 1 | at the request | the tool's cap | yes |
| Scene write | one per approach chosen, fixed at the request | at the request | the tool's cap, each | yes |
| Scene revise | 1 | at the request | quoted from the text's length, per pair | yes |
| Scene continue | 1 | at the request | the tool's cap | yes |
| Screenplay adaptation | one per scene kept after the preview | at the request | quoted per scene | yes |
| Scene review | 1 | when the run executes | 8000 tokens | yes |
| Playground, key test | 1, named credential | — | from the request | `own_keys` only |
| An extension's operation | as it declares | as it declares | as it declares | yes, through the same entry |

"Yes" means the inputs to the computation exist when the action is created; the computation itself is new for all of them, since today's estimates are measured ranges and not bounds.

What is missing, and how task Y2 fills it:

- **Outline tools assemble their context only when the run executes.** Y2 assembles it once more when the run is requested, to size it. The guard covers any change between the two.
- **Outline tools show no expected value.** Their runs already store a measurement; Y2 reads it through the same code as the scene tools.
- **`models.yaml` cannot say that a model's billed output may exceed `max_tokens`.** Y2 adds the mark of section 3.3.

### 3.5 Caps and budgets

- A credential's monthly cap belongs to the credential, so to `own_keys`.
- **The per-scene budget applies only when the action's payer does not reserve.** A reserving payer has already admitted the action for its ceiling; asking the author to confirm a budget in dollars as well would be a second gate in another unit. Scene spend, the monthly summary and every dollar total count `own_keys` actions only.
- The rules of `AGENTS.md` rule 7 on known, unknown and under-way costs hold for those dollar totals unchanged.

### 3.6 What the user sees

- Before an action: for `own_keys`, today's fields, unchanged. For another payer the response carries `quote` (`unit`, `low`, `high`, `ceiling`) in place of the dollar fields.
- Usage: token counts are shown for every action. For an action of another payer the dollar fields are absent and `amount` (`unit`, `value`) comes from `amounts`; an action the payer does not answer for shows no amount.
- The unit's name and any wording about it are the payer's messages (`x.{name}.…`). The core has no word for any unit but the dollar.
- Y2 returns the extension payer shapes from the backend. The generated personal-edition API types still describe its dollar responses. Y3 updates the front end and its generated response types to consume both shapes.

### 3.7 A deployment without `own_keys`

If an installed payer sets `replaces_own_keys`, the core does not register `own_keys` at start-up. Then:

- the credential routes, the playground route and the model-preset route are not mounted, and are absent from that server's OpenAPI;
- `GET /api/payers` does not list `own_keys`, and from that alone the shell leaves out the key screens, the playground and the key step of first run;
- tool readiness is computed for the payer the request would use;
- the credential tables stay in the schema, empty. Migrations do not differ between deployments.

### 3.8 Left out

- **A stored preference among payers.** The request names the payer (section 3.1).
- **A report of usage per user without content.** A payer keeps its own ledger from `settled` and does not need it. An operator's report does, but which accounts exist belongs to the identity extension, and the account pieces are being removed here (task P3). It is a small core service with no route — sums per user and month, no project or call ids — to be cut as its own task when the first consumer is designed (section 8, step 4).
- **Capabilities other than text.** `PlannedCall` names a capability so that image and audio calls can be planned later; their bounds are designed with their adapters.

## 4. Output modules

`AGENTS.md` rule 10 requires each output to be a module that declares its inputs, the capability it needs and the format it produces. The core's registry (`app/outputs/`, described in `text-outputs.md` section 8) holds the two core modules, `novel` and `screenplay`, and is closed: its ids, inputs and file formats are fixed lists in the contract.

**No extension registers an output module**, and `Extension` has no method for it. Since 2026-12-19 none is expected to: advanced screenplay work, storyboard and the media after it are core modules (section 1.1). Whether a media module joins the core's output registry, and what the contract then needs, is decided with the first media module, from what it actually reads. For every module:

- A module's model calls go through `app/ai/` with a call context like any other action.
- Capabilities beyond text (image, speech, video) are added to the core's model layer when the first module needs them, with their adapter and metering unit.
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
3. **Payer** — section 3, as tasks Y1–Y3 of section 15: the router behind `Payer` with `own_keys` unchanged, then the estimate and its ceiling, then deployments without `own_keys`.
4. **What an extension still asks of the core**: a report of usage per user without content (section 3.8). The router's `avoid` (task A1 of section 15) is now needed by the core's own second reviewer and is cut before it. A slot on the scene screen for extensions is no longer asked for: the review is a core screen (task 111).
5. **Organisations** — design first (section 6).

The review, the ledger, `guide` and the other writing features of section 1.1 are core work and follow their own designs and `personal-edition.md` section 8, not this order.

## 9. Decisions

**By the owner, 2026-12-19, "no feature locks"** (where it differs from the lists below, it decides):

- Every feature one writer can use goes into the personal edition, in this repository, used with the writer's own model keys: AI review, automatic checking against the ledger, the AI crew, learning style and preferences, translation, advanced screenplay work, storyboard, images, comics, audio, video.
- Payment covers only: the web edition's convenience and the AI usage it supplies; teams, administrators and compliance; a commercial licence for organisations that run Inkstage on their own server; and support.
- A licence check remains where a licence is sold. It is a fence for honest buyers and not an effort against tampering, and it is not in this repository.
- The review of a scene's text is the first of these to be built here (tasks 110 and 111).

**By the owner, 2026-12-14, second round** (recorded in `personal-edition.md`):

- This repository is the personal edition: one person, their own computer, their own keys. Accounts for several people and teams belong to the web edition.
- Earlier wording is not binding, since there are no users; new wording must be true.
- The screenplay as merged stays here. ~~Advanced screenplay work, storyboard and the media after it are extensions.~~ Replaced on 2026-12-19: they are core.
- The core stays AGPL.

**By the owner, 2026-12-14, first round:**

- Everything merged stays in the core, under the AGPL, and is never locked on the desktop package or a self-hosted server. No code moves and history is not rewritten.
- The manual story ledger will be built in the core.
- ~~Automatic checking, review by several AI reviewers, learning style and preferences, translation, every media output~~ (replaced on 2026-12-19: core), credits, membership and payment, teams and the hosted operator's console are extensions.
- ~~Extensions are offered only on the official hosted service.~~ Replaced: they are also planned under a commercial licence for an organisation's own server. The desktop package and the self-hosted open edition stay free and do not contain them.
- ~~The first extension is the review of written text.~~ Replaced on 2026-12-19.

**By the owner, 2026-12-11**, still standing: the open edition stays AGPL; prompts and genre lists of core tools stay in the core. Since 2026-12-19 that covers the prompts of every writing feature.

**By the architect**, for work the owner did not name one by one; the owner can move any of them:

- 2026-12-19: `guide`, extraction, `verify_idea`, `verify_online` and the pasted-passage reviewers are core, by the rule of section 1. The feature vocabulary of section 5 and the payer of section 3 stay as they are: they are how an account, billing or licence extension limits what it brings and charges for what it supplies, and the core still never asks either for a feature state.
- 2026-12-19: order. Task 110 (review logic) before the migration baseline (P5); task 111 (review screen) after 110; neither waits for P4, Y3 or A1; A1 before the second reviewer. Details in `personal-edition.md` section 8.
- 2026-12-19: administration and compliance are extension work, and no rule about reading another account's content is changed by this amendment (section 1.1).
- Earlier, still standing: the core defines no interface for counting uses (section 5), and no output-module registration for extensions (section 4). Extension screens are compiled into the build from a folder that is empty here (section 12). One owner behind one identity interface, isolation kept whole; opening without sign-in and what protects it; one migration baseline, once, before release; one page about the web edition (`personal-edition.md` sections 2, 3, 4 and 6).
- Earlier, replaced on 2026-12-19: the AI crew and the review panel as extensions; extraction as an extension; reviewers' prompts kept outside this repository.

## 10. What an extension builds on

`startup(core)` is called once, after the core's own recovery of interrupted work and before the server accepts requests. `Core` gives the objects core routes already use: the read and write session factories, the model router (and through it metering), the runner and the settings. In `startup` an extension settles what a crash left open in its own tables: runs still marked running, and reservations (section 7, rule 8).

**Identity records.** Use `app.core.identity` in the caller's write transaction. The caller locks an existing user before changing account state, issuing a session or revoking sessions. The services leave commit and rollback to the caller. The extension owns authentication and account management policy.

- `create_user` creates an enabled user ready for first run from a display name and locale, with a persistent id and no access through the shipped identities.
- `lock_user` locks and refreshes the user in the write transaction and reports a missing id as `not_found`.
- `set_user_enabled` changes the user's enabled state and revokes all sessions in the same transaction when disabling.
- `create_session` stores the token hash, key hash and expiration for an enabled user and returns the persisted session id.
- `revoke_sessions` ends a user's sessions and can keep one session by id.
- `revoke_session` ends one session by user and session id and is safe to repeat.

**Account audit.** Save `core.audit` from `startup` and use its `record` method in the transaction that changes the account or session. The writer accepts the extension's registered actions, an actor UUID and a user or session target UUID. Details may contain known field names under `fields` and UUID strings under `actor_id`, `target_id`, `user_id` and `session_id`. `app.core.audit.read_entries` returns audit metadata without tiers, newest first, using the last entry's UUID as the cursor for the next page. Page sizes run from 1 to 100. The caller applies its own authorization before reading.

**Background work.** A multi-call action of an extension runs on the core's runner (`app/services/runner.py`), exactly as the core's assist runs do: `POST` stores a run row and returns `202`, `spawn` runs the coroutine, the coroutine opens short transactions for status and results and holds none across a provider call. Stop, cancel and orderly shutdown are the runner's. An extension creates no `asyncio` task of its own.

**Progress.** The core's long actions are polled today, with progress kept in the runner. An extension does the same. When the core moves progress to SSE it will be one mechanism for both; an extension does not open an event stream of its own before that.

**Model calls.** Only through the router in `app/ai/`, inside an action opened with the core's metering, with a call context naming the user, the action, the project and a role. An extension's roles are named `x.{name}.…`; a role the catalogue does not map falls back to the tier, and the operator maps it in `config/models.yaml` like any other. The provider-SDK import ban applies to an extension's code unchanged. Failover, the rule against sending a billed request twice, spending caps and usage records are the core's and cannot be configured by an extension. Once section 3 is built, an extension opens its actions with a payer and an estimate of its own planned calls, through the same entry the core uses.

**Prompts.** A core feature's prompts are in the core's prompt directory, whichever feature it is. An extension that has prompts of its own keeps them in its own package, as versioned files in the format the core uses (a `version:` header line), reads them with its own loader, and records on each run the versions it used. The core's prompt directory is for core tools only.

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

### Sign-in for an extension's identity

An overlay that supplies the frontend for the server's selected `Identity` calls `registerSignIn` from one of its discovered `*.route.tsx` modules in `extensions` mode. The app rejects a second registration at startup. Supply these parts through `shell/sign-in`.

- `Screen` is shown while signed out. After the identity's sign-in request succeeds, call `signedIn(key)` with the issued session key, or `signedIn(null)` for an identity without a separate key. The shell stores it and reads `GET /api/current-user` to confirm the session. If `signedIn` returns `false`, the screen should end the newly issued session and show its storage error.
- `sessionKey` supplies synchronous `read()` and `write(key)` functions for the key only. `write(null)` removes it and `write` reports whether it succeeded. The shared clients use the key for same-origin API requests, including streams. The shell removes it on sign-out and when it learns the session has expired. The identity owns cookie and session issuance, verification and revocation.
- `signOut` supplies a translated `labelKey` and a `perform(api)` function that ends the identity's server session. The shell offers to flush unsaved drafts before calling it, then clears session state and returns to the signed-out screen on success. Saved local drafts stay scoped to their author.
- Optional `Gate` wraps the signed-in shell, including first run. It receives `user`, `children`, a `signOut` control and `refresh()`, which rereads the current user after an identity-specific step. Render `children` once the account is ready and keep the route in place while the step runs. The identity enforces the step on the server and allows `GET /api/meta`, `GET /api/current-user`, and its own step and sign-out routes while the account is gated. A password-change flow can use `password_change_required` in the current-user answer and `auth.password_change_required` for requests that encounter that requirement during the session.

The overlay sign-in replaces the launcher handoff, shortcut screen, start-password settings and local lock action. Locale and first-run completion belong to the current user. The core's `create_user` service initializes new users for the wizard. The shell reads `first_run` from `GET /api/current-user`, sets the interface language through `PUT /api/current-user/locale`, and completes first run through `POST /api/current-user/setup-complete`. An identity using the core session service sets `request.state.core_login_session_id` to the authenticated session UUID so preference writes can recheck it under the user lock. The personal edition retains its existing URLs and uses the same stored preferences.

Considered and not taken: loading an extension's script at run time from the server (two copies of React to reconcile, a content-security policy to loosen, no shared type check, and a path by which a database or server setting loads code); publishing the core web app as a library that the extension builds against (it would turn the shell's internals into a public API to keep stable). Copying into the tree costs one copy step and gives one build, one type check and one set of rules.

## 13. Versions and tests

- **One number.** The core holds `EXTENSION_API`, an integer raised whenever the `Extension` protocol or a rule the loader checks changes incompatibly. An extension states the number it was built for; a mismatch stops the server at start. API 2 adds `identity()` and rejects overlapping table prefixes. API 3 adds `payers()`. API 4 adds `audit_actions()`. API 5 changes the payer hooks to receive estimates and the expanded `CallRecord`.
- **One pin.** Everything else an extension uses is internal to the core (section 10). So an extension's repository pins **one core commit**, builds and tests against exactly that commit, and the hosted service deploys the pair. Moving the pin is a change like any other in that repository, with the suites below run on it.
- **Database.** On upgrade the core's migrations run first, then each extension's. When an extension moves its pin, its CI upgrades a database that already holds extension rows from the old core commit to the new one and checks that the rows and their foreign keys are intact.
- **The core's suites with an extension installed.** The isolation registry and the route allow-list are built from the core's entries plus entries contributed through the entry-point group `inkstage.extension_tests`. With none installed that group is empty and the core's CI is unchanged. With an extension installed, the generic tests cover its tables and routes with no copy of them in the extension: every owned model is registered, every route is exercised or allow-listed, cross-owner reads answer 404, owned foreign keys are composite, append-only triggers match the model metadata, and the SQL guards hold.
- An isolation contribution can list its mapped account infrastructure tables in `account_tables`, with a reason for each table having no `owner_id`. The test entry-point name matches the extension name. An identity contribution also supplies `create_account(session, *, management, locale)` and `sign_in(client, user_id)`. The factory provisions both ordinary accounts and accounts with the extension's management rights. Sign-in authenticates through the installed identity. The harness supplies its own test identity when no identity fixture is contributed.
- A sample extension under `server/tests/` exercises the loader, the checks of section 2 and the contribution path. It is loaded by the tests through the loader's own entry; it is not installed and not shipped.
- The isolation contribution lists each extension JSON column by table and column name in `undo_json_columns`. A `snapshot` declaration explains why the column has no live references. A `live_reference` declaration identifies a column with references that adoption undo must preserve. The inventory rejects live references and foreign keys to undo targets until adoption undo provides an extension hook.
- On SQLite and PostgreSQL, CI installs a sample wheel with both entry points into a temporary directory. The backend check runs the focused installed-wheel tests, including the installed identity and account infrastructure table. A parallel job runs the full isolation suite with the same wheel.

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

## 15. The payer as tasks

Three tasks in order, and one beside them. The coordinator writes the task files. Y1 and Y2 get an architect final review (model layer, money); Y3 and A1 are reviewed by the coordinator, with the architect reading A1's router diff.

**With P3** (`personal-edition.md` section 8): Y1 and Y2 can run beside it. They touch `app/ai/`, the metering models and the assist and scene services; P3 touches accounts, permissions, the CLI and sign-in screens. Expect small conflicts in `main.py`, the test identities and migration numbers; whichever merges second rebases. Y3 changes the shell, first run and the usage screens, which P3 also edits, so Y3 starts after P3 is merged. All three land before the migration baseline (P5).

### Y1 — The router behind `Payer` (backend)

Scope: the protocol of section 3.2 and `payers()` on `Extension` with `EXTENSION_API` 3; `own_keys` as a payer built on today's credential code; the router resolving through slots (section 3.3); `actions.payer` and `actions.payer_error`; `credential_ref` and the nullable `credential_id` on `model_calls` and `model_call_pending`, with their constraint and the append-only triggers kept; `open`, `settled` and `close` called inside the transactions of section 3.2, with the savepoint rule; **one function through which every action ends**, replacing the direct status updates in start-up recovery and stale-action marking; `GET /api/payers`; the request field that names a payer on the routes that start an action. The sample extension gains a payer that keeps a small owned ledger table and answers credentials from memory.

Tests: with no extension, every existing router, metering, cap, budget and recovery test passes unmodified, and the exported OpenAPI differs only by the new optional field and `GET /api/payers`. With the sample payer: an action records its payer and its calls carry the `ref` and no credential id; a refusing `open` creates no action and spends nothing; no fallback to `own_keys`; `settled` once per attempt including a failed one and an abandoned one settled at start-up; `close` once for success, failure, cancel, project deletion, stale marking and a restart in the middle, each checked by a crash between the provider call and the record; a raising `settled` or `close` keeps the core's record and sets `payer_error`; the payer receives no text (a test walks every field it is given); a named credential is refused under the sample payer; a payer credential never reaches a log, a response or a table. Isolation and completeness suites with the sample's table. SQLite and PostgreSQL.

Acceptance: `own_keys` behaviour unchanged, shown by the unmodified tests; migrations pass `alembic check` and upgrade a database holding calls and pending rows.

Out of scope: estimates, ceilings, budgets, anything in `web/`.

### Y2 — Estimate and ceiling (backend)

After Y1. Scope: `estimate` and its types (section 3.4); the byte bound with a per-adapter framing allowance; the mark in `models.yaml` for unbounded output; `actions.ceiling_nusd` and the guard in the dispatch transaction, with `ai.ceiling_reached` in both locales; skipping unpriced and unbounded pairs for a reserving payer; the estimate passed to `open` for every operation of the table; outline tools sized at the request and given an expected range; the per-scene budget and the dollar totals limited to `own_keys` actions (section 3.5); `quote` in preview and start responses and `amount` in the usage responses for other payers (section 3.6).

Tests: for every operation in the table, with the fake adapter reporting the largest usage the bound allows, the recorded cost is at most the ceiling; a property test over random requests that the byte bound is never below the fake tokeniser's count; an extra call, a context grown after the estimate, and a failed attempt with reported usage are each refused by the guard before anything is sent, leaving no pending row; an over-reporting provider is recorded as reported, marked, and stops the next call; an unknown-usage call holds its ceiling in the guard; concurrent calls of one action cannot together pass the ceiling; the budget confirmation does not appear under the reserving sample payer and still appears under `own_keys`; dollar totals ignore the sample payer's actions; with no extension every existing estimate and budget response is byte-identical.

Acceptance: as Y1, plus the table of section 3.4 holds as a parametrised test that fails when an operation that calls a model is not listed.

Out of scope: `web/`; any change to how `own_keys` estimates are shown.

### Y3 — No `own_keys`, and the payer's unit on screen (backend and frontend)

After Y2 and P3. Scope: `replaces_own_keys` and the routes of section 3.7 left unmounted; tool readiness per payer; the shell reading `GET /api/payers` once, leaving out the key screens, the playground and the first-run key step when `own_keys` is absent; estimate and usage screens showing `quote` and `amount` with the unit's name from the payer's messages; the completeness suite accepting the unmounted routes only when a replacing payer is installed.

Tests: with no extension, no screen, route or request changes (the smoke test and the OpenAPI export are unchanged, apart from one request to `/api/payers`); with the sample payer replacing `own_keys`: the three route groups answer 404 and are absent from OpenAPI, no navigation entry or first-run step mentions keys, a scene run shows the quote in the sample's unit and no dollar sign, the usage page shows amounts and token counts, and a missing unit message fails the locale test.

Acceptance: `lint`, `type-check`, `test` and `smoke` pass with and without the sample overlay; no core locale file names a unit other than the dollar.

Out of scope: any balance, top-up or price screen; a stored payer preference.

### A1 — The router's `avoid` (backend)

Independent of Y1–Y3 in design; cut after Y1 to avoid editing the router twice. Scope: `generate_text` and `stream_text` accept `avoid`, a set of providers and of provider–model pairs already used in this action. Candidate pairs that match move behind those that do not; with `strict`, they are removed and the call fails with `ai.no_usable_credentials` when none is left. Nothing else changes: the same failover rule, records and caps. Under a reserving payer the ceiling already covers every candidate, so it is unaffected.

Tests: order with and without matches; `strict` with none left; an avoided pair is still used as the last resort when not strict; no change when `avoid` is empty (existing router tests unmodified).

Out of scope: choosing what to avoid, which is the caller's.
