# Backend development

The backend API: a local owner with an append-only audit log, owner-scoped
projects and encrypted model credentials, a model router with usage metering,
project settings and rules, and characters and world entries with version history.
The API reference is available at `/docs` of a running server.

After changing the API contract, follow the [API file regeneration instructions](../web/README.md#after-changing-the-backend-api).

## Setup and run

Install Python 3.12 and uv. Run all commands below from `server/`:

```sh
uv sync --locked
# Optional: copy .env.example to .env and adjust the settings.
# Set INKSTAGE_MASTER_KEYS before starting the server (see below).
uv run alembic upgrade head
uv run alembic check
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for OpenAPI, or request
http://127.0.0.1:8000/api/health. Health executes a database query and returns
`{"status":"ok","database":"ok"}`; a database failure returns a localized 503.

`INKSTAGE_DATA_DIR` defaults to the repository's `data/`. Relative data
directories are resolved against `server/`, independently of the working
directory, and created at application or migration startup. Without a database
URL override, the SQLite file is `<DATA_DIR>/inkstage.db`.
`server/.env.example` documents every setting. Supported locales are a JSON
array; only the supplied English and Simplified Chinese catalogues are accepted.
An empty environment variable is treated as unset, so the corresponding
`.env` value applies when present and the setting otherwise uses its default.

Set `INKSTAGE_WEB_DIR` to the built web app directory containing `index.html`.
Relative paths are resolved against `server/`. The server can run without a web
build. With a build, it serves files at the same origin as the API and serves
`index.html` for client-side routes. Requests for missing assets under
`/assets/` return 404. Assets under `assets/` with an eight-character Vite hash
containing an uppercase letter, digit, underscore, or hyphen can be cached for
one year. The app shell uses `Cache-Control: no-store`. The web mount sends
`Referrer-Policy: no-referrer`.

`GET /api/meta` is public and remains available during a forced password change.
It returns the server version, public URL (null if unset), supported locales,
default locale and whether the listener uses a start password for network access.

To open the personal edition from source, build the web app in `web/` and run
`uv run python -m app.launch start` from `server/`. The launcher handles migrations
and opens the browser. A directly run Uvicorn process is useful for health checks
and OpenAPI. Use the launcher to obtain a local browser session.

The application uses a single process. Each request database dependency owns one
transaction, committing on success or rolling back on failure. Routes use
`SessionDependency`, which finishes the transaction before sending the response
so commit failures also return the safe error envelope. SQLite connections
enable foreign keys and WAL. Use generic SQLAlchemy `JSON` for future JSON columns.
Revision 0002 creates users, sessions, and audit_log after the empty baseline.
SQLite uses explicit transactions so savepoints cannot commit an account
independently of its audit entry.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest
uv run alembic upgrade head
uv run alembic check
```

Tests use temporary SQLite files by default. For PostgreSQL, create a dedicated
empty test database and set its URL before running the same suite:

```sh
export INKSTAGE_TEST_DATABASE_URL='postgresql+asyncpg://test_user:CHANGE_ME@localhost/inkstage_test'
uv run pytest
INKSTAGE_DATABASE_URL="$INKSTAGE_TEST_DATABASE_URL" uv run alembic upgrade head
INKSTAGE_DATABASE_URL="$INKSTAGE_TEST_DATABASE_URL" uv run alembic check
```

In PowerShell, use `$env:INKSTAGE_TEST_DATABASE_URL='...'` and
`$env:INKSTAGE_DATABASE_URL=$env:INKSTAGE_TEST_DATABASE_URL`.
Use a dedicated, disposable database: account tests upgrade and downgrade the
application migrations and remove account/session/audit tables during cleanup.
Tests never call AI providers or external HTTP services.
The SQLite pragma test is skipped on PostgreSQL; the PostgreSQL TRUNCATE test is
skipped on SQLite. All shared behavior runs on both. CI runs lint, format,
strict typing, tests, and migration checks in both
database jobs on every push and PR.

## Local sessions

The personal edition creates its owner on startup. For an older database, it
adopts the administrator and retains that password as the start password. The
launcher reports how many other accounts are still in the database.

| Endpoint | Input and behavior |
| --- | --- |
| `POST /api/local/session` | Redeems a launcher token within 30 seconds. An already authenticated browser keeps its current session. Otherwise the exchange yields a cookie and key or a password challenge |
| `POST /api/local/session/password` | Checks the start password and completes the local challenge. A network listener uses the password alone |
| `GET /api/current-user` | Reports the current user, language and first-run state |
| `PUT /api/local/password` | Sets, changes or removes the start password and ends other sessions |
| `DELETE /api/local/session` | Locks Inkstage when a start password is set and gives the browser a password challenge on loopback. The browser uses `?lock=false` to discard a session it could not store, without creating a challenge |

The HttpOnly cookie uses SameSite=Strict and includes an installation identifier.
Send its accompanying key as `X-Inkstage-Session-Key`. The server stores digests
of both values. The launcher sends its token in a browser URL fragment. On a
second start it authenticates the request and response using separate HMAC
proofs and the private key in the launcher lock file.

Set `INKSTAGE_PUBLIC_URL` explicitly and set a start password before the launcher
can listen beyond loopback. Use TLS, preserve the public Host header and rate-limit
password attempts at the proxy. The app derives the write Origin allowlist and
Secure cookie setting from the public URL. GET, HEAD and OPTIONS are read-only.
Cross-site API requests and WebSockets are refused. Loopback page aliases redirect
to the canonical origin when the launcher uses a loopback URL.

Network password attempts use a limit per source IP and a global ceiling of 100
attempts in the same 15-minute window. A limit returns HTTP 429 with `Retry-After`
in seconds. Without trusted proxy headers, clients reaching Inkstage through the
same proxy share its IP limit. The launcher honors forwarded headers only when
`proxy = true` in `launch.toml`, and only from a loopback peer. Configure that
proxy to replace client-supplied forwarded headers. For a separately managed
ASGI server, disable proxy headers unless you explicitly configure trusted peers.

Project and scene browser downloads use a keyed POST to
`/api/projects/{project_id}/export/ticket` followed by a GET with the ticket
and the session cookie. The ticket lasts 60 seconds and binds the session and
exact export parameters. The first matching GET consumes it. Uvicorn omits
query strings from access logs. Configure the same omission in any other
ASGI server or proxy.

Run `uv run python -m app.launch reset-password` to replace a forgotten start
password. It prompts without echo and ends all owner sessions. The legacy
account CLI and policy stay in the source until P3.

## Projects and credentials (Task 003)

The Task 003 branch adds owner-scoped projects at `/api/projects` and credentials
at `/api/me/credentials`. Both require an authenticated account. Collection
requests accept `offset` (default 0) and `limit` (default 50, maximum 100).
Projects take a name and a BCP 47 writing language such as `zh-Hans`. Deleting
a project hides it and keeps its row.

Credentials take a provider, label, API key, and optional tier model mapping,
priority and monthly cap. Only `openai_compatible` takes a base URL, which it
requires. The default accepts HTTPS with public addresses only. An operator
can set `INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true` for local HTTP or private
unicast addresses. URLs cannot include user information, queries or fragments.
The server resolves the host at save time. Task 004 is responsible for
checking the address at use time. No provider calls are made in this task.

Credential responses show a masked key. PATCH can change metadata or set
status to active or disabled. DELETE revokes the credential and erases the
encrypted key while retaining the row. Monthly caps use nonnegative decimal
strings in the API and are rounded half-up to whole nano-USD when stored.

### Set up and rotate master keys

From `server/`, run `uv run python -m app.cli generate-master-key`. Put the
generated key in `INKSTAGE_MASTER_KEYS` using a protected local `.env` or
your deployment's secret configuration. Keep it out of shell history and Git.
Startup refuses a missing or invalid setting. **Anyone with the database and
the corresponding master keys can decrypt stored credentials.**

To rotate:

1. Stop the server and other credential writers. Back up the database and
   keep its existing master keys in protected storage.
2. Generate a new master key. Set `INKSTAGE_MASTER_KEYS` to a comma-separated
   list with the new key first, followed by the keys used by existing rows.
3. Run `uv run python -m app.cli rotate-master-keys`. Rotation commits all
   credentials and a system audit entry together. If a row cannot be
   decrypted, the command fails and leaves the database unchanged.
4. After a successful run, configure the server with the new key alone and
   restart. Keep old keys protected for any backups still encrypted with them.

## Model playground and metering (Task 004)

To verify with your own provider account:

1. From `server/`, install the locked dependencies and apply migrations with
   `uv sync --locked` and `uv run alembic upgrade head`.
2. Copy `config/models.example.yaml` to `config/models.yaml`, replace the model
   placeholders with current model IDs and set `INKSTAGE_MODELS_FILE=config/models.yaml`.
   The default catalogue's placeholder model IDs are never sent.
   The shipped `config/pricing.yaml` covers the suggested models in the presets.
   To use custom rates, copy `config/pricing.example.yaml` to a separate file,
   enter prices as quoted USD per million units and point `INKSTAGE_PRICING_FILE`
   to that file.
3. Configure the master key and start through the launcher. Add a dedicated test key through
   `POST /api/me/credentials`. Use `anthropic` for Claude, `openai` for
   OpenAI, or `openai_compatible` with the provider's API base URL.
4. POST `{"tier":"fast","prompt":"Say hello in one sentence.","max_tokens":32}`
   to `/api/playground/generate`. To select an explicit model, replace
   `tier` with `credential_id` and `model`. Repeat with `"stream":true`
   and inspect the event stream in an HTTP client that displays SSE.
   The stream emits `delta` events and a terminal `done` or `error` event.
5. Check `GET /api/me/usage/actions/{id}` using the returned `action_id`, and
   `GET /api/me/usage/summary?month=YYYY-MM` using the current UTC month.
   Compare each recorded unit with the provider's usage and configured price.
   Reasoning tokens are already in the billed output count. Use a short sample
   prompt because the two live calls may incur a provider charge.

Claude uses Messages, OpenAI uses Responses, and OpenAI-compatible endpoints
use Chat Completions. Each compatible call resolves and validates its base URL
again and connects to a validated address without following redirects. Link-local
addresses are blocked even with the local network override. DNS timeout
defaults to five seconds. Provider timeout defaults to 300 seconds.

Monthly credential caps are a best-effort brake based on known completed costs
in the current UTC month. A call that crosses the limit or concurrent calls may
overshoot. Every known cost line counts toward the cap, even for a call with
unknown cost. The credentials list sets `cap_unreliable` when any call in the
month has unknown cost, because the known total is a lower bound. Usage and
cost are reported as unknown when the necessary provider counts or prices are
missing. No prompt or model output is stored in the metering tables.

## 试用 / Trial

请先安装 Python 3.12 和 uv。以下命令都在仓库的 `server/` 目录执行。

1. 运行 `uv sync --locked`。启动器会配置本机地址和加密钥匙。
   如果需要自定义模型配置，可把 `.env.example` 复制为 `.env`。
2. 把 `config/models.example.yaml` 复制为 `config/models.yaml`，把
   `text.fast` 和 `text.strong` 下的占位模型换成你实际能用的模型 ID，删除
   未使用的条目。将 `INKSTAGE_MODELS_FILE` 设为 `config/models.yaml`。
   程序随附的 `config/pricing.yaml` 包含预设型号的价格。若要使用自定义价格，
   可将 `config/pricing.example.yaml` 另存为新文件，填入对应型号的价格，
   再将 `INKSTAGE_PRICING_FILE` 指向该文件。
3. 在 `web/` 运行 `pnpm install --frozen-lockfile` 和 `pnpm build`。回到
   `server/`，用 `uv run python -m app.launch start` 启动墨台，保留启动窗口。
4. 在浏览器中选择界面语言，添加模型密钥并创建项目。选兼容 OpenAI 的服务时，
   也要填写服务地址和模型。
5. 在另一个终端进入 `server/`，运行 `uv run python scripts/trial.py`。
   按中文提示选项目、选 UTF-8 大纲文件，确认切分后再采纳。随后按脉络树
   的编号运行工具，给每条方案选「会留 / 不会留 / 错的」，也可以采纳中意的方案。
   大纲上限是 30,000 字符。等待答复时按 Ctrl-C 会请求取消本次运行。
6. 汇总默认放在个人目录的 `~/inkstage-trial/` 下。想换目录就加
   `--out 目录路径`，该目录须在仓库之外。只分享
   `trial-summary-<日期>.md`，其中只有状态、评分计数、费用和你自己写的备注。
   备注请勿粘贴大纲或方案，原稿和方案也请勿放进仓库。

试用脚本只连接本机 Inkstage。若要让大纲在模型生成时也留在本机，请使用本机
的模型服务，且两个模型档位都只配置本机服务。若该服务要求开启
`INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true`，请仅对可信的本机服务使用该设置。

## Bundle export and import limits (Task 020)

`GET /api/projects/{project_id}/export?format=bundle` includes the complete
download even when it exceeds the size or record limits of
`POST /api/projects/import`. For those downloads, `Inkstage-Import-Exceeds`
lists the exceeded limits as comma-separated names. `bytes` measures the
encoded JSON body. The record counts use `rules`, `entities`,
`entity_revisions`, `outline_nodes` and `ideas`. Downloads within those limits
and Markdown exports omit the header.
The header reports only size and record limits, so import may still reject a
bundle with invalid content even if the header is absent.

## Errors and shared types

Errors use `{"error":{"code":"...","message":"...","params":{}}}`.
Validation errors have code `validation_failed` and put their list of
`{field,type}` records in `params.errors`, preserving the object-shaped
`params` contract. Validation values and exception text are never returned.
Unknown framework errors are translated without exposing their detail text.
Unhandled exceptions keep the same safe 500 envelope. One error log records only
the exception class and route template (for example `/api/items/{id}`), with no
exception message, traceback, raw path, query string, or request body.

The logged-in user's locale takes priority. Otherwise `Accept-Language` supports
quality weights; any Chinese tag maps to `zh-CN`. A supported match or the
configured default is used. Missing message
keys fall back to English, then the code. Error parameters must contain safe
metadata only, never manuscript or other user content.

`RecordMixin` supplies UUID identifiers and aware UTC creation timestamps;
`UTCDateTime` rejects naive input and restores timezone information on SQLite.
`Nusd` aliases SQLAlchemy `BigInteger`. Money helpers accept `Decimal` USD,
round half-up once to integer nano-USD, and return exact decimal USD strings.



