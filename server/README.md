# Backend development

The backend API: accounts and roles with an append-only audit log, owner-scoped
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
default locale and `setup_required`. Setup is required while the database has
zero accounts, counting accounts of every role and status. The response is
independent of the launcher token configuration.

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

## Accounts and CLI

Apply migrations before creating accounts. The CLI acts as the server operator;
successful commands record a system audit entry in the same transaction.
Run `uv run python -m app.cli --help` for the command list.

```sh
uv run python -m app.cli create-admin --email admin@example.test
uv run python -m app.cli create-user --email writer@example.test --role user
uv run python -m app.cli set-role --email writer@example.test --role operator
uv run python -m app.cli disable-user --email writer@example.test
uv run python -m app.cli enable-user --email writer@example.test
uv run python -m app.cli reset-password --email writer@example.test
uv run python -m app.cli audit list --limit 50
```

Create/reset commands prompt for a password without echo. Alternatively use
`--password-stdin` to read one line from a secure pipe. Passwords are never
command-line arguments and must have at least 10 characters (maximum 1024).
`create-user` supports `--display-name` and roles `super_admin`, `operator`,
or `user`. New accounts use the configured default locale.

Only `create-admin` can create the first admin; a unique partial index prevents
a second. The admin cannot be disabled, enabled, or demoted. Password reset
works for all accounts; admin reset remains CLI-only.

Non-admin creation and reset require a password change at next login. Admin
creation/reset do not set that flag. While the flag is set, authenticated API
requests may only use `auth/me`, `auth/password`, and `auth/logout`.
Log out before attempting another login with that cookie.

`audit list` outputs JSON lines, newest first. `--before <entry UUID>` continues
from a previous entry; `--limit` accepts 1–1000. Listing itself records
`audit.listed` after reading, so that new entry is not part of its own output.
Audit details contain IDs and changed field names, never account display names,
email addresses, passwords, or creative content.

## HTTP authentication

| Endpoint | Input / behavior |
| --- | --- |
| `POST /api/auth/login` | JSON `email`, `password`; sets the session cookie |
| `GET /api/auth/me` | Safe profile, including role and password-change flag |
| `GET /api/current-user` | The selected identity's current user ID, display name and locale |
| `POST /api/auth/password` | JSON `current_password`, `new_password`; keeps only this session |
| `POST /api/auth/logout` | Revokes this session and clears its cookie |
| `PATCH /api/me` | Optional `display_name` and `locale`; role/status fields are rejected |

The cookie contains a random 256-bit token. Only its SHA-256 digest is stored.
Cookies are HttpOnly and SameSite=Lax, lasting 30 days unless configured otherwise.
Set `INKSTAGE_PUBLIC_URL` to the HTTP or HTTPS origin users open in their browser,
for example `http://127.0.0.1:8000` for local Swagger or `https://inkstage.example`
behind a TLS proxy. This setting adds exactly that origin to the default write
allowlist and sets the cookie Secure flag according to the scheme.
`localhost` and `127.0.0.1` are different origins.

Explicit values in `INKSTAGE_ALLOWED_ORIGINS` (a JSON list of exact origins) and
`INKSTAGE_COOKIE_SECURE` override their derived values independently. Without a
public URL or explicit overrides, cookies are Secure and the write allowlist is
empty. API clients must send an allowed `Origin` for methods other than GET,
HEAD and OPTIONS. API requests with `Sec-Fetch-Site: cross-site` are refused.
The development web build and the API share FastAPI's origin.

The server accepts `Host` values for `127.0.0.1`, `localhost` or `[::1]` on
its listener port, and for the hostname and port in `INKSTAGE_PUBLIC_URL`.
A reverse proxy must preserve the public `Host`, including a nondefault port.
Set a public URL explicitly before listening beyond loopback. The launcher refuses
to start without it, and a directly run ASGI server refuses requests on
non-loopback addresses without it.

Project and scene browser downloads use a signed-in POST to
`/api/projects/{project_id}/export/ticket` followed by a GET with the ticket
and the session cookie. Each ticket is valid for one export and its exact query
parameters for up to 60 seconds. Issuing a ninth live ticket for a session
discards that session's oldest ticket. A HEAD probe leaves the ticket unused.
A GET spends it before export, so a browser retry needs a new ticket. The screen
ignores a second click while the first request is pending. A new click after
that issues a fresh ticket. Uvicorn's access log omits query strings, and proxies
must also omit them from access and error logs.

`INKSTAGE_SETUP_TOKEN` is reserved for the launcher. For a first run the
launcher supplies a fresh token of at least 32 characters in the server process
environment. Leave this setting unset in hand-written configuration and use
`create-admin` for a server started directly.

Login and health remain public without a valid cookie; account/profile endpoints
require a live session and active account. Login failures for unknown email,
wrong password, disabled account, and lockout use the same error envelope.
Login and current-password checks share a counter per email. Each verification
reserves a slot before running. By default, the fifth reservation within
15 minutes blocks additional checks for 15 minutes unless a check succeeds and
clears the counter. A wrong current password or a blocked password-change
attempt returns HTTP 403 with `auth.current_password_incorrect`.
The counter is process-local, consistent with the single-process deployment.

Password reset, disable, and role changes revoke all sessions. Changing one's
password revokes all other sessions. No endpoint deletes a user.

`INKSTAGE_POLICY_FILE` defaults to `config/policy.yaml` and is validated at
startup. Roles and permissions are an allowlist; admin has all known permissions
implicitly, ordinary users have none, and operators cannot manage peers.
Policy changes require restart. Model/pricing loaders remain for later tasks.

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
3. Configure the master key and local browser origin as described above, start
   the server, then sign in. Add a dedicated test key through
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

1. 运行 `uv sync --locked`，把 `.env.example` 复制为 `.env`。运行
   `uv run python -m app.cli generate-master-key`，把生成的密钥填入
   `.env` 的 `INKSTAGE_MASTER_KEYS`。本机用 HTTP 时，设置
   `INKSTAGE_PUBLIC_URL=http://127.0.0.1:8000`。若已有
   `INKSTAGE_COOKIE_SECURE` 或 `INKSTAGE_ALLOWED_ORIGINS`，显式值优先。
2. 把 `config/models.example.yaml` 复制为 `config/models.yaml`，把
   `text.fast` 和 `text.strong` 下的占位模型换成你实际能用的模型 ID，删除
   未使用的条目。将 `INKSTAGE_MODELS_FILE` 设为 `config/models.yaml`。
   程序随附的 `config/pricing.yaml` 包含预设型号的价格。若要使用自定义价格，
   可将 `config/pricing.example.yaml` 另存为新文件，填入对应型号的价格，
   再将 `INKSTAGE_PRICING_FILE` 指向该文件。
3. 运行 `uv run alembic upgrade head`，再运行
   `uv run python -m app.cli create-user --email writer@example.test --role user`。
   换成自己的邮箱，按提示输入初始密码。用
   `uv run uvicorn app.main:app --host 127.0.0.1` 启动服务器，保持该终端开着。
4. 在浏览器打开 <http://127.0.0.1:8000/docs>。展开 `POST /api/auth/login`，
   点击 **Try it out**，填邮箱和初始密码，点击 **Execute**。首次登录后用
   `POST /api/auth/password` 提交 `current_password` 和 `new_password`。
   再展开 `POST /api/me/credentials`，填 `provider`、`label` 和 `key`。
   如果用 `openai_compatible`，同时填模型服务的 `base_url`，并在模型配置
   里使用对应的提供方和模型 ID。
5. 在另一个终端进入 `server/`，运行 `uv run python scripts/trial.py`。
   按中文提示登录、选项目、选 UTF-8 大纲文件，确认切分后再采纳。随后按脉络树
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



