# Task 016 — Trial script

> 中文摘要：试用脚本。所有者在自己电脑上，不写代码，就能用真实大纲走完设计第 15 节的试用：登录本机服务器、选项目、导入大纲并确认、看带编号的脉络树、选工具运行、逐条看方案并标记"会留 / 不会留 / 错的"、可选采纳，最后写出只含数量和所有者备注的汇总文件。交互式命令行，提示语用中文。只调用已有的 HTTP 接口。

**Prerequisite:** Task 014 merged. No server change, no migration, **no new dependency**. **Read `AGENTS.md` (rule 1), `docs/design/outline-and-assist.md` §15, and the assist and outline routes (`app/api/assist.py`, `app/api/outline.py`) first.**

**Review:** coordinator review only.

## Goal

The owner runs the §15 trial on their real outline without writing code, and shares only a summary that contains no outline or option text.

## Scope

### 1. `server/scripts/trial.py`

Run as `uv run python scripts/trial.py`. Uses **only the existing HTTP API** (with `httpx`, already a dependency); never reads or writes the database and never calls a model provider. Interactive; **every prompt and message to the owner is in Simplified Chinese**.

At start it prints, in Chinese: the outline and the results stay on this computer; do not put them in the repository (`AGENTS.md` rule 1). Then the output directory.

**Output directory:** default `~/inkstage-trial/` (outside the repository), overridable with `--out DIR`. The script refuses a directory inside the repository.

Flow:
1. **Log in** to the local server (default `http://127.0.0.1:8000`, `--server URL`): ask email and password (password not echoed, never written to disk). Then list the owner's projects and let them **pick one or create a new one** (name asked).
2. **Import the outline:** ask for a local text file path; refuse files over 30 000 characters with a clear message. Run `import_outline` (anchor: end of the root level), poll until finished, **show the split** (indented titles, state, first line of each body), ask "采纳这个切分吗？(y/n)"; on yes, adopt the option unchanged. The step can be skipped when the project already has an outline.
3. **Show the outline tree** with a number per node (`[12]`), indentation, state and a pin mark.
4. **Choose a tool** from a menu:
   - `bridge` — choose the start and the end node by number (either may be left empty for a one-ended stretch), optional note;
   - `justify` — choose a node, type what must be true;
   - `ground_emotion` — choose a node (refused with a Chinese message if it has no purpose);
   - `enrich_cast` — whole outline or a stretch (start and end numbers), optional note.
   Submit, then poll every 2 seconds with a simple progress line until finished. Ctrl-C cancels the run through the API.
5. **Show every option in full**, one at a time: its nodes (title, state, body, purpose, people), `holds_because`, `draws_on`, `does`, `sets_up`, `costs`, `conflicts_with`; for `justify` also `why_it_happens`, `why_it_lasts`, `cause_kind`; for `enrich_cast` first the gap reading, then each figure's fields (who, wants, own logic, methods, line, not a mask, ties, enters at, scale) and its side-line nodes. Show the run's status and `partial`.
6. **Mark each option:** 1 会留 / 2 不会留 / 3 错的, plus an optional one-line note. After all options, offer to **adopt one** (by number, unchanged); report success or the API error (`assist.anchor_changed`, `assist.outline_changed` — offer to accept the changes and retry — etc.) in Chinese.
7. Back to the menu (another tool, show the tree again, or finish).

### 2. Summary file

On finish (and after every run, so nothing is lost if the window closes), write `trial-summary-<date>.md` in the output directory. Per run: tool, status (`succeeded` / `partial` / `failed` with error code), number of options, counts of 会留 / 不会留 / 错的 / 未标记, known cost and number of calls with unknown cost, and the owner's notes. Totals per tool at the end. **The summary contains only counts, tool names, status, costs and the owner's own notes — no outline text, node titles or option text.** Full results for the owner's own reading may be written to a separate `trial-details-<date>.md` in the same directory, labelled in Chinese as not to be shared.

Errors from the API are shown with their translated `message` (the script sends `Accept-Language: zh-CN`), no stack traces for expected errors.

### 3. `server/README.md` — section "试用 / Trial"

Step by step, for someone who does not program: start the server; create the account (CLI); add a model key through the API docs page; copy `models.example.yaml` and set the models; run the script; where the files go; what to share (the summary only).

## Tests required

With the fake provider and scripted outputs, drive the script's flow end to end (inputs fed programmatically, no network beyond the in-process test client): log in → create project → import and adopt → tree → one `bridge`, one `justify`, one `enrich_cast` → mark options → adopt one → finish. Assert: the summary has the right counts and costs and **contains none of the outline or option text** used in the test; files are written only under the temporary output directory; a directory inside the repository is refused; a file over 30 000 characters is refused.

## Acceptance criteria

The owner can do the §15 trial (except `stress_test`, step 5) by answering the script's questions. CI green on both databases.

## Out of scope

Any server change, any UI, uploading results anywhere.
