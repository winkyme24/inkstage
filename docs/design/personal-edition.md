# The personal edition — design

> 中文摘要：所有者 2026-12-14 重新定了界限，这份文档覆盖同一天早些时候写下的划分。
>
> **这个仓库是墨台的"个人版"**：一个人，在自己的电脑上，用自己的模型密钥，把一本小说从想法写到成书。它要实用，也要有亮点（第 1 节的清单）。个人版只有一位主人，无需注册，双击快捷方式就能打开。
>
> **所有者 2026-12-19 决定：不锁功能。**一位作者自己用得上的功能全部做进个人版，用作者自己的模型密钥：AI 审稿、按账本自动查漏洞、AI 剧组、文风与偏好学习、翻译、进阶剧本、分镜、图像、漫画、有声、视频。本文第 1.1、5、6 节已按此改写。
>
> **另有官方网页版**，在另一个不公开的仓库里做，写作功能与个人版相同。它多出来的是：不用安装、不用自己管密钥（模型用量向网页版购买），团队、管理员与合规，以及支持服务；另有给机构自己部署、供多人使用的商业授权。价格不写在这里。
>
> **这份文档定了六件事：**
> 1. 个人版有什么（第 1 节），哪些是现在就有的，哪些是计划。
> 2. 不用登录怎么保证安全（第 2 节）：只在本机监听；启动器每次给浏览器一个一次性口令换取会话；会话除了 cookie 还要一把只存在墨台自己页面里的钥匙，因为浏览器不按端口区分 cookie，本机别的端口上的服务也会收到它；检查请求来源（精确到端口）和主机名，防止别的网站借浏览器访问；可以自己设一个启动密码；要让别的电脑访问时必须设密码。
> 3. 多账号怎么拿出去（第 3 节）：核心只问一个问题"现在是谁在用"。个人版的答案永远是那一位主人；网页版由私有仓库回答。按人隔离数据的底座、会话、只能追加的记录，全部留在核心，因为网页版跑的是同一套核心。
> 4. 数据库迁移历史（第 4 节）：现在先不压缩，等界限清完、正式发布之前压成一个新基线，只压一次。
> 5. **影视剧本（第 5 节）**：现有的"逐场改编、导出剧本"在个人版。进阶改编（跨场合并拆分、分集、节奏、全剧一致）和剧本之后的分镜也做在个人版，属于计划。
> 6. 个人版里可以有一页介绍网页版（第 6 节），只此一页，不放灰按钮，不打断写作。
>
> 第 8 节把这些切成任务，按"先清界限、再搬代码、再做新功能"排序。在代码真正改完之前，README 只按现状说话。

Status: **for review.** Author: architect, on the owner's decisions of 2026-12-14 (second round) and the coordinator's proposals A–I. It replaces, where they differ, `extension-points.md` as revised earlier the same day; that document is amended to point here.

**Amended on 2026-12-19** by the owner's decision of that day, "no feature locks": every feature one writer can use is built in the personal edition, for use with the writer's own model keys. Sections 1.1, 5 and 6 are rewritten for it and section 8 gains its first tasks. Sections 2, 3, 4 and 7 are unchanged.

## 1. What the personal edition is

One person, on their own computer, with their own model keys, taking a story from an idea to a finished book and to the other forms it can take. No account to register, nobody else's data, no permissions to manage.

### 1.1 What it has

**Today** (merged and working):

| | |
| --- | --- |
| Start | A Windows package that needs no installation. Open from the shortcut without signing in. First run asks for the interface language and offers a model key and a project. Backup, restore and start-password reset shortcuts are included |
| Plan | Projects; an outline as a tree; an idea pool; cards for characters, places, factions, items and lore; project rules and rigour settings |
| Help on the outline | Ask a question in the light of the outline; bridge a gap; make a turn hold; open a thin node into beats; ground an emotion in events; enrich the cast; arrange loose fragments; paste an outline and have it split. Every suggestion can be edited, adopted, and undone |
| **Stress test** ★ | Reads a stretch of the outline as a sceptical reader and reports what will not hold: a link nobody will believe, a missing cause, a thread opened and never closed, a climax that has not been earned |
| Write | Scene planning; working drafts; versions that are never overwritten; choosing the text that goes into the book |
| **Writing with a model, with the bill in view** ★ | Approaches, a draft, a revision to your instruction, a continuation. Before every run: exactly what will be sent, what was cut for size, and an estimate of the cost. A budget per scene |
| Your own voice | Style samples you paste are sent with the writing request |
| Bring a manuscript | Import Word, plain text or Markdown; review the chapter breaks |
| **Take it with you** ★ | Export the book as Word, plain text, Markdown or EPUB. Export the whole project as one file and import it anywhere. Export any part as Markdown |
| **Costs you can trust** ★ | Usage per key and per model; unknown costs are shown as unknown, never as zero; a monthly cap per key |
| Safety of the work | Draft recovery; a trash for projects, outline, cards, ideas and rules; adoption records |
| Language | English and Simplified Chinese interface, independent of the language you write in |
| Screenplay | Adapt chosen prose into a screenplay, one scene at a time or up to ten per run; compare, edit and choose versions; export as Word or plain text |

**In development for the personal edition:** review of a scene's text by AI reviewers. The logic reviewer comes first (tasks 110 and 111); the setting reviewer, an independent second reviewer and the director follow, each as its own task.

**Planned for the personal edition** (owner, 2026-12-19: every feature one writer can use):

| | |
| --- | --- |
| Story ledger | Kept by hand: who knows what, promises owed, foreshadowing, what a change affects. Then extraction that proposes entries, and automatic checking of the text against the ledger and the cards |
| `guide` | For an author who starts from nothing |
| The AI crew | Actors who see only what their character knows, and a director, on the scene workbench |
| Voice | Learning style and preference notes from the author's edits; the notes are the author's to read and change |
| Translation | Of a work |
| Advanced screenplay work | Section 5 |
| Media | Storyboard, images, comics, audio, video |
| Start | One-command Docker start |

All of them run on the author's own model keys through the core's model layer, and none checks a feature state, a plan or a balance (section 1.2). The order is set from use, one design at a time; nothing in this list is promised for a date.

**Not in the personal edition**, because one writer on their own computer has no use for them: accounts for several people, teams, administration and compliance for a deployment with several accounts, the hosted service's own billing and operation, and licence checking for organisations. They are extensions (`extension-points.md` section 1).

★ marks what the personal edition leads with.

### 1.2 What is said about it

Earlier wording is not binding: there are no users yet. What is written from now on must be true when it is written:

- The README describes the personal edition as it is on `main`, and lists planned changes as plans. A sentence that a task will make untrue is changed by that task, in the same PR (section 8 names them).
- "Complete" is not claimed in general. The claim is the concrete one of section 1.1: from an idea to an exported book, on your own machine, with your own keys.
- **What is in this repository is AGPL and is not locked**: no code here checks a feature state, a plan or a balance. This is a statement about this repository's code, not about what the web edition charges for.
- Code that a task moves out of this repository stays in its public history under the AGPL (section 7).

## 2. One owner, no sign-in

### 2.1 The model

The personal edition has **one owner**. There is no registration, no email, no role. The owner is created silently at first start. Every owned row belongs to them.

### 2.2 The threat and what answers it

A local web server with no sign-in is reachable by more than its user. The design must stop each of these:

| Who | How | Stopped by |
| --- | --- | --- |
| Another machine on the network | connects to the port | the server listens on loopback only |
| A web page from another site, open in the same browser | sends requests to `127.0.0.1` | no session without the launcher's token; `SameSite=Strict` cookie; on `/api`, the origin check on every request that changes anything and the fetch-metadata check on all of them; no CORS headers, so it cannot read an answer |
| A page served from **another port of this machine** | the browser treats it as the same site, so `SameSite` does not hold it back and the fetch-metadata check does not see it as foreign | changes: the `Origin` check compares scheme, host **and port**. Reads: no CORS headers, and the session key below, which such a page cannot obtain |
| A service on another port of this machine that the owner's browser visits | cookies are not separated by port: the browser sends it Inkstage's cookie | the cookie alone opens nothing: every `/api` request must also carry the **session key**, which the browser keeps per origin, port included, and never sends on its own (2.3) |
| A web page using DNS rebinding | makes its own name resolve to `127.0.0.1` | the `Host` header must be one of the server's own names |
| Another program or another OS user on the machine | calls the API directly, or reads the browser command line on a system that exposes it | the one-use launch token expires in 30 seconds and the browser redeems it even if a session is already open. Reopening uses a challenge authenticated with the launcher’s private lock-file key. Set a start password on a shared machine because a process that sees the token may redeem it before the browser does |
| Someone else sitting at the computer | opens the app | optional start password (2.4) |

Not defended, and said so in the guide: a program already running as the owner's own OS account. It can read the data folder directly.

### 2.3 Opening the app

1. The launcher starts the server bound to loopback and creates a **one-time token**: random, single use, short-lived, kept in memory.
2. It opens the browser at the app with the token in the URL **fragment**, which is never sent to a server and never logged. The page removes it from the address bar, as the setup page does today.
3. The page posts the token to `POST /api/local/session`. The server compares it in constant time, consumes it, and answers with two things for one row in `sessions`: the session cookie (`HttpOnly`, `SameSite=Strict`, long-lived, its name carrying an identifier of this installation so that two instances, or another local application, do not overwrite each other's cookie), and a **session key** in the response body. The page keeps the key in the browser's storage for its own origin and sends it in a request header on every `/api` call. The server stores only a hash of each.
4. Later visits in that browser need nothing. A browser without the cookie gets a page that says to open Inkstage from its shortcut; starting the shortcut again asks the running server for a new token over the launcher's existing local channel.

Every request, token or not:

- **Host check.** The `Host` header must be `127.0.0.1`, `localhost` or `[::1]` with the server's port, or the configured public host. Anything else is refused before routing.
- **Origin check, on `/api` only.** A request with a method other than `GET`, `HEAD`, `OPTIONS` must carry an allowed `Origin` matching scheme, host and port.
- **Fetch-metadata check, on `/api` only.** A request under `/api` whose `Sec-Fetch-Site` says `cross-site` is refused whatever its method. It is not applied to the pages and static files: following a link or a bookmark from another site to Inkstage is a cross-site top-level navigation and must work, and those files hold nothing of the owner's. A request without the header (an older browser) is judged by the other checks.
- **Session key.** Every `/api` request except the token exchange, start-password step and ticketed downloads must carry the session key that belongs to its cookie. Either one without the other is refused as not signed in.
- **No CORS headers are ever sent**, so a page of any other origin, another local port included, cannot read an answer.
- **`GET`, `HEAD` and `OPTIONS` change nothing.** This is what lets them pass without an `Origin`. The isolation suite exercises the route table with a runtime guard that refuses to open a write session during a safe-method request. Download tickets are consumed in memory.

**Why a key beside the cookie.** A browser scopes cookies and "same site" by host, not by port. Another program serving pages on `127.0.0.1` is therefore same-site to Inkstage, and receives Inkstage's cookie when the owner's browser visits it. Browser storage is scoped by origin, port included, and is never sent by the browser itself, so the key reaches only Inkstage's own pages. A cookie that leaked to another port is useless without it. The key is readable by script on Inkstage's own pages; the cookie is not. Each covers the other's weakness. The app uses `fetch` for API calls that carry the header, including streams. For browser-managed downloads, an authenticated POST issues a random ticket bound to the session and the exact export parameters. The download link carries the ticket in place of the header, and the session cookie is still required. The ticket expires after 60 seconds and the first matching GET consumes it in memory. That consumption is the only state change on the download GET. HEAD leaves the ticket untouched. A retry needs a fresh ticket. Tickets must be kept out of access logs, errors and audit records.

### 2.4 A start password, and reaching it from elsewhere

- The owner may set a **start password**. It is stored as an argon2 hash. When set, exchanging the token is not enough: the page asks for the password before the session is created. The existing login throttle applies.
- **Lock Inkstage** appears when a start password is set. The authenticated lock request requires the session cookie, key and normal request protections. It ends that session and, on loopback, gives that window a one-use password challenge. The challenge is held in memory and expires within the regular session lifetime. A password change invalidates it. Unlocking uses the same password verification and throttle as opening from the shortcut.
- **Listening on anything but loopback requires a start password.** The server refuses to start otherwise, with a message that says how to set one. On a non-loopback address there is no launcher token; sign-in is the password alone, over the address the operator configured, and the existing warnings about HTTPS and secure cookies apply.
- The password is reset from the launcher's shortcut, as today.

### 2.5 A database that already has an account

Only development databases exist. For them: the existing `admin` becomes the owner, even if that account was disabled. Its password becomes the start password and can be removed in settings. A forced password change still pending is honoured. On the first unlock from the shortcut, Inkstage explains that the old sign-in password is now the start password. If the database holds other accounts, the personal edition opens the owner's data only, leaves the others' rows untouched, and says at start how many accounts it is not showing. No data is deleted or reassigned.

### 2.6 What changes in the first run

The setup wizard asks for the interface language, offers a model key that can be skipped and helps create or import the first project. A browser with neither the session nor a launcher handoff sees directions to open the shortcut. When setup is complete, the browser opens the last project it remembers, or the project list.

## 3. Taking multi-account out

### 3.1 The one question

The core asks one thing of the outside: **who is the current user of this request?** It gets a user id or nothing. Everything below that line is unchanged: `owner_id` on every owned row, the scoped repositories, the session guards, composite foreign keys, 404 for what is not yours, the isolation suite.

```python
class Identity(Protocol):
    async def current_user(self, request: Request) -> User | None: ...
    async def check_request(self, request: Request, user: User | None) -> None: ...
    def routers(self) -> list[APIRouter]: ...      # its own sign-in routes
```

- **`LocalOwner`** is the default identity (section 2). P1's email implementation stays unmounted until P3 removes it.
- At most one extension may supply an identity. Its routes take the place of the default identity's routes. This joins the extension interface at `EXTENSION_API` 2 (`extension-points.md` section 13).
- The application resolves the user once per routed request, using the route's existing read session, and uses their locale for errors. The core applies its origin policy and invokes the selected identity's request checks, including checks on routes from ordinary extensions. The email implementation owns the forced-password-change check and its route exemptions. The core checks Host, Origin and fetch metadata before routing. The core shell reads `GET /api/current-user`. The selected identity's own routes handle any account-specific profile and sign-in steps.
- Core code never asks what kind of identity is in use, and never reads a role.

### 3.2 What stays, what goes, what is only no longer shown

| Piece | Verdict | Why |
| --- | --- | --- |
| `owner_id`, `OwnedMixin`, repositories, guards, the isolation suite | **stays, unchanged** | The web edition runs this core. Taking isolation out would be expensive and dangerous, and would leave the hosted service to rebuild it |
| `users` table | **stays**, slimmed at the baseline (section 4) | Every owned row points at it |
| `sessions` and the session cookie | **stays** | The personal edition uses them (section 2) |
| Password hashing, the login throttle | **stays** | The start password uses them |
| Append-only mechanism (triggers, ORM guard, the completeness test) | **stays** | Usage records and revision histories depend on it |
| `audit_log` table and the helper that writes it | **stays**; the core writes few entries: start password set, changed or removed, network listening enabled, password reset from the launcher | The mechanism is shared; the web edition's management actions write to the same table |
| Roles (`admin` … `user`), the hard rules between tiers, `config/policy.yaml`, `require(permission)` | **goes** to the private repository | One owner has no tiers. Today the code is small: no HTTP route uses `require` yet |
| CLI `create-admin`, `create-user`, `set-role`, `disable-user`, `enable-user`, `audit list` | **goes** | Account management. `reset-password` stays, for the owner |
| Audit visibility by role | **goes** | It is a rule about tiers |
| Email sign-in, `/api/auth/login`, the account step of setup, forced password change for created accounts | **goes** with the identity implementation | Replaced here by section 2 |
| `users.email`, `role`, `status`, `created_by_id` | **no longer read by the core** now; removed from the core's table at the baseline, where the private identity keeps its own | Avoids rebuilding the parent of every owned table twice |
| Planned and never built: admin console API, API tokens | **not built here** | They are account management |

What is kept in `AGENTS.md` as a rule for everyone, because it protects authors on every edition: **no code path lets one account read another's creative content.**

### 3.3 Order

The interface comes first and moves nothing (task P1). The personal sign-in is built behind it (P2). Only then are the role and account pieces deleted from this repository (P3), after the private repository has taken its copy. At every step the suite passes and the app starts.

## 4. Migration history

There are 23 migrations and no database with real work in it: the trial package handed over on 2026-12-14 has not been started, and development databases can be left behind by exporting their projects.

| | Keep the chain | One new baseline |
| --- | --- | --- |
| Removing the account columns from `users` | a batch rebuild, on SQLite, of the table every owned table points at | written as it should be |
| Test time | every test database replays 23 steps; the PostgreSQL job is slow | one step |
| Existing databases | upgrade in place | cannot upgrade: export each project with the old program and import it into the new one; model keys are entered again |
| Risk | the riskiest kind of migration, written for databases that do not exist | a database someone forgot about is stranded until exported |
| Work | one hard migration with its data cases | rewrite the baseline once; retire the tests of individual old migrations; the launcher refuses an older database with a message that says what to do |

**Ruling: one new baseline, once, and not yet.** It is made as the last step of clearing the boundary (task P5), after the account pieces have left, and before the first public release or the first hosted deployment, whichever comes first. Until then nothing is dropped from `users`: the core simply stops reading the account columns (task P3), which needs at most a migration that makes them nullable. After the baseline the chain is never rewritten again, and every later upgrade is in place.

This differs from the coordinator's proposal D on one point: a database made before the baseline is carried over by export and import, not upgraded in place. Between now and the baseline, in-place upgrade works as today.

Condition before P5 is dispatched: the owner confirms that no database holds work that has not been exported.

## 5. Screenplay

Decided by the owner on 2026-12-14.

**The screenplay that is merged stays in the personal edition**: adapting chosen prose scene by scene, comparing and choosing versions, exporting Word or plain text. Turning a scene into script form is a basic conversion; locked away alone it would be worth little, and it is what makes the personal edition useful to someone who writes for the screen.

**Advanced screenplay work is built here too** (owner, 2026-12-19, replacing the placement of 2026-12-14): adaptation across scenes (merging and splitting), episodes and their structure, pacing, consistency over a whole script, and what comes after the script: storyboard and video. It is planned, not started, and gets its own design. It reads and writes the data the personal edition already has (`scene_versions` and `scene_drafts` with `format = screenplay`, `scene_adaptations`, the `screenplay` layout); whether it needs a new bundle format version is decided in that design.

## 6. One page about the web edition

The personal edition may contain **one page**, working title "On the web edition", reached from the account area of the navigation: a plain statement of what the web edition is for and a link to it. Since 2026-12-19 that is not a list of writing features, because the two editions have the same ones: it says nothing to install, AI usage bought from the service in place of your own key, accounts for teams, and support.

- It is the only place. No disabled buttons, no badges, no banners, no dialogs, nothing inside the writing screens, nothing at start.
- Its text is part of this repository, in both languages, and names only what exists on the web edition on the day of the release. It carries no prices.
- It makes no network request. The link opens in the browser like any other.

This replaces the earlier rule that no core screen mentions an extension.

## 7. Licence

The core stays under the AGPL-3.0, for the reason it was chosen: anyone who offers a modified Inkstage as a network service must publish their changes, which is what keeps another party from taking the personal edition closed and running a competing service on it. That reason is stronger, not weaker, now that the web edition is the business.

The owner, as the only copyright holder, can use the core together with the private modules. That position, the contributor agreement needed before any outside code is merged, and the terms of the web edition are to be confirmed by a lawyer; nothing here is legal advice. Git history is not rewritten: code that leaves this repository remains in its history under the licence it was published with.

## 8. Tasks

In the order "clear the boundary, then move code, then build new things". Each is one PR. The coordinator writes the task files. Tasks E2 and E3 of `extension-points.md` section 14 are unaffected and continue.

### P0 — Say what is true (docs; merged with this design)
This PR: the README and the rule documents describe the present state and the plan separately.

### P1 — The identity interface
Scope: the `Identity` protocol; today's email sign-in wrapped as the core's only implementation, with no behaviour change; every use of "current user" goes through it; `Extension.identity()` and the new `EXTENSION_API` number, with the sample extension supplying a fake identity in tests.
Tests: the whole suite passes unchanged; with the sample identity, core routes see its user and the core's sign-in routes are absent; two extensions supplying one stop the start; no core module outside the identity package reads `role`, `status` or `email` (a source test).
Acceptance: no visible change. Review: **architect final review** (sign-in, sessions).
After: E2 (it also touches the loader).

### P2 — Open without sign-in
Scope: section 2 in full: `LocalOwner`, the launcher's one-time token and `POST /api/local/session`, the host, origin and fetch-metadata checks, the session key, `SameSite=Strict`, the optional start password, the refusal to listen beyond loopback without one, section 2.5 for an existing database, the setup wizard without its account step, the sign-in screen reduced to the start password, launcher messages in both languages.
Tests: each row of the table in 2.2 as a test, including a forged `Host`, a missing and a foreign `Origin`, `Sec-Fetch-Site: cross-site`, `Sec-Fetch-Site: cross-site` on a page request (served) and on an `/api` request (refused), an `Origin` with the right host and another port, the cookie without the session key and the key without the cookie, two instances on one machine keeping separate cookies, the route-table test that safe methods write nothing, a source test that no link or form in the web app points at `/api` without a ticket, a replayed token, an expired token, a token for another instance; start refused on a non-loopback address without a password; throttle on the start password; an existing database with one account and with several; the smoke test opens the app with no sign-in.
Acceptance: a new user double-clicks and writes; the README's start section is rewritten in this PR. Review: **architect final review**.
After: P1.

### P3 — Remove roles and account management
Scope: delete `permissions.py`, `policy.yaml`, the tier rules, the account CLI commands except `reset-password`, `audit list`, email sign-in and its screens; the core stops reading the account columns (a migration makes them nullable if needed); `AGENTS.md` rules 4 and 5 take their final wording (already written, marked "after P3").
Tests: the isolation suite and the append-only tests pass unchanged; removed commands and routes answer as unknown; the core's few audit entries (3.2) are written in the same transaction as their action.
Acceptance: nothing in the repository mentions a role. The private repository has taken its copy of what it needs **before** this merges. Review: **architect final review** (roles, audit).
After: P2, and the private repository's skeleton.

### P4 — The page about the web edition
Scope: section 6. Tests: one navigation entry, no request made, both languages, no other screen changed. Review: coordinator.
After: P2. Not before the web edition exists to link to.

### P5 — One baseline
Scope: section 4. Tests: an empty database migrates to a schema equal to the models on both databases; the launcher refuses an older database with the documented message and changes nothing in it; extension migrations still run after the core's. Acceptance: the owner's confirmation of section 4 is recorded in the PR. Review: **architect final review**.
After: P3.

### Then
New things for the personal edition, in an order set from use.

**First, the review of a scene's text** (owner, 2026-12-19):

- **Task 110 — the logic reviewer, backend.** [Task file](../tasks/110-review-logic.md). It adds a core migration, so it merges **before P5**, which then folds it into the baseline. It does not wait for P4, Y3 or A1.
- **Task 111 — the review screen.** [Task file](../tasks/111-web-review.md). After 110. It does not wait for Y3: it shows cost through the shared estimate and cost components, so Y3's change to those reaches it.
- Later, each its own task with prompts by the architect: the setting reviewer; an independent second logic reviewer with reconciliation, which needs the router's `avoid` (A1, `extension-points.md` section 15); the director.

Then, one design each: the story ledger kept by hand, `guide`, Docker, and the rest of the list in section 1.1.
