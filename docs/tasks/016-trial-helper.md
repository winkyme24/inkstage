# Task 016 — Trial helper

> 中文摘要：试用小工具。所有者要用自己真实的大纲试用 `bridge`、`justify`、`ground_emotion`、`enrich_cast`（设计第 15 节），但现在还没有界面，手工调接口太麻烦。做一个本机运行的命令行小工具：登录本地服务器，导入大纲文件，列出带短编号的节点，在指定节点上运行工具并等待结果，把每次的方案写成本机的 Markdown 文件，作者在文件里给每条方案打"留 / 不留 / 错"，最后汇总打分和每次花费。只调用 Inkstage 自己的接口，不改服务器，所有稿件和结果只存在本机 `data/trial/` 下（已被 git 忽略）。

**Prerequisite:** Task 014 merged. No server change, no migration. **Read `AGENTS.md` (rule 1) and `docs/design/outline-and-assist.md` §15 first.**

**Review:** coordinator review only.

## Goal

The owner runs the design §15 trial on their real outline in a few commands, rates every option in a text editor, and reports only the counts and costs.

## Scope

`server/scripts/trial.py`, run as `uv run python scripts/trial.py <command>`. It talks **only to the Inkstage HTTP API** (with `httpx`, already a dependency), never to a model provider. Settings in `data/trial/config.json` (server URL, email; the password is asked interactively and never stored). Everything it writes goes under `data/trial/` (git-ignored, `AGENTS.md` rule 1); nothing is printed beyond ids, titles and counts.

Commands:
- `login` — asks for email and password, stores the session cookie in `data/trial/session` (file mode 600 where the OS supports it).
- `import <file> [--name NAME]` — creates a project, runs `import_outline` with the file's text, waits, adopts the single option unchanged at the end of the root level, and remembers the project id. Refuses files over 30 000 characters (the tool limit) with a clear message.
- `tree` — prints the outline as an indented list with a short number per node (`#12`) and its state and pin; the number→id map is saved in `data/trial/nodes.json`.
- `bridge #A #B [--note TEXT]`, `justify #N --need TEXT`, `ground_emotion #N [--note TEXT]`, `enrich_cast [--note TEXT]` — start the run, poll every 2 s until it finishes (Ctrl-C cancels the run through the API), then write `data/trial/runs/<NN>-<tool>.md`: the tool, the anchor titles, status, `partial`, cost (`known_cost_usd`, `unknown_cost_calls`), then every item with all its fields readable, and under each option a line `Rating: [ ] keep  [ ] no  [ ] wrong` and `Note:`. Prints the file path.
- `report` — reads every run file, counts the ticked ratings per tool (an `x` in one box), and prints a table: tool, runs, options, keep, no, wrong, unrated, total known cost, unknown-cost calls. This table is what the owner shares.
- `adopt <run-file> <option-number>` — optional: adopts that option unchanged through the API (for trying the result in the outline).

Errors from the API are shown with their `code` and translated `message`; no stack traces for expected errors.

## Tests required

With the existing test client (no network, fake adapter): `import` → `tree` → one `bridge` and one `enrich_cast` run → files written with the rating lines → ratings ticked in the files → `report` counts them correctly. A file over 30 000 characters is refused. Nothing is written outside the temporary trial directory.

## Acceptance criteria

The owner can do the whole §15 trial (except `stress_test`) with these commands and a text editor. CI green on both databases.

## Out of scope

Any server change, any UI, uploading results anywhere.
