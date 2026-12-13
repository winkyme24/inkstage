# Extension points — design

> 中文摘要：墨台分成两部分。**这个仓库（AGPL）是完整的开源版**：一个作者自己部署、用自己的模型密钥、把故事写出来，所需的一切都在这里。官方托管服务和商业合作另外会用到一些不公开的模块（平台点数、团队功能、分镜/漫画/有声/视频等制作类输出），它们放在另一个私有仓库里，作为"扩展"装到核心上。本文只规定核心一侧的接口：扩展怎么被加载、能接在哪四个地方、必须遵守哪些规则。核心永远不依赖扩展；不装任何扩展时，开源版功能完整，且开源版里的功能永远不会被"功能开关"锁住。

Status: **approved by the owner, 2026-12-11.** Tasks are cut from section 8.

## 1. Two parts

| | Where | Licence |
| --- | --- | --- |
| **Core** — everything one author needs to build a story with their own model keys on their own server | this repository | AGPL-3.0 |
| **Extensions** — what is needed to run a service for many people, and production modules for teams and studios | a separate private repository | commercial |

The rule that decides where a thing goes: *if a single author self-hosting with their own keys needs it to write their story, it is core.*

**Core, always:** outline, assist tools and their prompts, genre lists, reviews, idea pool, cards, the story layer and scene workbench, text outputs (novel, screenplay), import and export, own-key credentials, routing, usage metering, accounts and roles for a self-hosted server, the audit log, basic administration, and **all** isolation and credential-protection code.

**Extensions:** a platform key pool with prepaid credits; organisations and teams; media outputs (storyboard, comic, audio, video) and the visual and voice consistency they need; the operator's console for a hosted service.

Two promises the core keeps, and the README states:
1. With no extension installed the core is a complete product. Nothing in it is a stub that only an extension fills in.
2. **No feature of the core is ever gated by an entitlement** (section 5). Entitlements apply only to features an extension registers.

## 2. Loading

- An extension is a Python package installed beside the server by the **server operator**. It is found through the entry-point group `inkstage.extensions`; each entry point returns one `Extension` object. There is no upload, marketplace or runtime install, and no setting in the database can load code.
- The core **never imports an extension**, and no core test needs one. CI for this repository runs with none installed.
- At startup the server logs the name and version of every loaded extension. `GET /api/extensions` returns, to any signed-in user, the list of names and the features each registers (no secrets, no versions), so the frontend can show or hide entries.
- An extension runs in the server process with the server's full trust. The rules in section 7 are obligations on the extension's code, checked by its own review and tests; the core cannot enforce them by sandboxing.

```python
class Extension(Protocol):
    name: str                      # lowercase, [a-z0-9_], unique
    version: str
    def routers(self) -> list[APIRouter]: ...          # mounted under /api/x/{name}/
    def payers(self) -> list[Payer]: ...               # section 3
    def output_modules(self) -> list[OutputModule]: ...# section 4
    def entitlements(self) -> Entitlements | None: ... # section 5; at most one extension may supply it
    def owned_models(self) -> list[type]: ...          # for the isolation registry, section 7
    def migrations(self) -> str | None: ...            # path to its own Alembic directory
```

Tables of an extension are named `x_{name}_…` and are migrated by the extension's own Alembic branch with its own version table. An extension never alters a core table.

## 3. Who pays for a call (`Payer`)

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

Rules:
- The router, adapters, retry rules, IP pinning and metering stay in the core and are the same for every payer (`AGENTS.md` rule 2). A payer supplies credentials; it never makes a provider call itself.
- **A payer never receives prompt or response text.** It receives the estimate (token and unit counts) and usage events (counts and cost). This is what lets the hosted service say that its billing code does not see manuscripts.
- The core always writes its own usage records, for every payer, in nano-USD at the catalogue price, with unknown cost kept as unknown. What a payer charges its user is the payer's own ledger and is never written into core usage tables.
- A credential returned by a payer is used for that call only and is never stored, logged or returned by any API.
- `Estimate` is an upper bound from `max_tokens` and the context size, labelled approximate. The core computes it; it is also what the UI shows before an action starts.

## 4. Output modules

`AGENTS.md` already requires each output to be a module that declares its inputs, the capability it needs and the format it produces. This section fixes the registration.

```python
class OutputModule(Protocol):
    id: str                 # "novel", "screenplay" in core; extensions add their own
    feature: str | None     # entitlement feature name; None for core modules (always)
    inputs: frozenset[str]  # which parts of the story layer it reads
    capabilities: frozenset[Capability]
    produces: str           # media type or bundle format
    async def run(self, ctx: OutputContext) -> None: ...
```

- A module reads the story through `OutputContext`, which is bound to one user and one project and exposes owner-scoped read services only. It never receives a database session it could use unscoped.
- Its model calls go through `app/ai/` with a call context like any other action, so payer, metering and retry rules apply unchanged.
- Capabilities beyond text (image, speech, video) are added to the core's model layer when the first module needs them; the adapter and metering unit are core, the module is not.
- Core modules are registered the same way as extension modules, so the path is exercised without any extension.
- `text-outputs.md` section 8 says what of this is built with the first two modules, and adds `formats` and `render` for a module that produces a file at once.

## 5. Entitlements

Whether a user may use a feature that an extension registered.

```python
class Entitlements(Protocol):
    async def state(self, user: UUID, feature: str) -> Allowed | Trial | Locked: ...
    async def consume(self, user: UUID, feature: str, action_id: UUID) -> None: ...
        # called once when an action using the feature succeeds; never for failed or interrupted ones
```

- `Trial` carries `remaining: int` and optional `limits` (a small JSON object the module itself interprets, for example a maximum length). `Locked` carries a `reason` code.
- With no entitlements supplied, every registered feature is `Allowed`.
- The core checks the state before starting an action that needs a feature and refuses with `feature.locked` (403, `params: {feature, reason}`). `GET /api/features` returns the state of every registered feature for the current user.
- Feature names registered by extensions are namespaced `{extension}.{feature}`. **The core registers no feature names**, which is how promise 2 of section 1 is kept; a test asserts it.
- How a feature becomes unlocked (plans, top-ups, contracts) is entirely inside the extension.

## 6. Organisations — not an extension point yet

Teams need projects that several accounts can open. That changes who owns a row, which is `AGENTS.md` rule 3 and the centre of the isolation design. It is **not** to be added by an extension reaching around the ownership rules. It needs its own design in this repository (an organisation as an owner in its own right, explicit membership, and the isolation suite extended to cover it) before any code. Until then extensions must not share one user's creative content with another account by any means.

Owner's decision, 2026-12-13: organisations are not built now, and nothing in ownership or metering is changed in preparation for them.

## 7. Rules every extension must follow

1. `AGENTS.md` applies in full: no content in logs, all model calls through `app/ai/`, error envelope, locales, soft deletion, integer money.
2. Every extension table that holds user data uses `OwnedMixin` and `OwnedRepository`, and is listed in `owned_models()`. The isolation suite and the route-completeness test are run in the extension's CI with the extension installed, and must pass with its routes and tables included.
3. An extension adds no way for any account, including the operator's, to read another user's creative content.
4. An extension never writes to core append-only tables except through the core's services, and never alters core tables.
5. Routes are mounted only under `/api/x/{name}/`. An extension does not replace or wrap a core route.
6. Anything about money in an extension (credits, top-ups) follows the constraints already recorded in `docs/tasks/backlog.md` under "Platform key pool and credits".

## 8. Build order

1. **Loader and surface** — entry-point discovery, router mounting, `GET /api/extensions`, `GET /api/features` with the `feature.locked` error, the isolation registry accepting extension models, and a tiny test extension under `server/tests/` that exercises all of it. **Built later than the frontend shell** (decided 2026-12-13; the earlier plan was to build the two together): it comes with the first thing that needs an extension, the hosted service or the first closed module. Nothing built in the current phase is an extension, so with the loader in place both endpoints would return empty lists. The frontend shell builds only two seams now, so that no screen changes when this step arrives: a navigation registry that core screens already use to register their entries, and a features hook that answers "nothing registered" from a constant and makes no request. Architect final review (first PR of a new layer).
2. **Payer** — refactor the router's credential selection behind `Payer`, with `own_keys` as the only payer and no behaviour change; `actions.payer`; `Estimate`. Built when work on the hosted service starts. Architect final review (model layer).
3. **Output module registry** — with the first core output module.
4. **Organisations** — design first (section 6).

## 9. Decisions confirmed by the owner (2026-12-11)

- The open edition stays complete and AGPL; income comes from the hosted service (prepaid credits), from commercial agreements with business customers, and from closed production modules.
- Prompts and genre lists stay in the core.
- Trials and unlocking of closed modules exist only on the hosted service and are decided inside the extension.
