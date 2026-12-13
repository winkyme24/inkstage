# Task 032 — One-command launcher

> 中文摘要：启动器统一处理本地配置、主密钥、端口和数据库备份。重复启动会打开已有服务，首次设置可继续完成。备份校验失败或数据库版本过新时停止启动，保留作者的数据。

**Prerequisites:** Tasks 023 and 029 (B3 and B4). Read G3 in section 7, section 8, sections 9.1–9.2 and 9.4–9.6, and B7 in section 13 of `docs/design/frontend.md`.

**Review:** Coordinator review, then architect final review.

**Review follow-up:** Display the sign-in email in the local administrator reset window as specified by G9. Provide the Restore Inkstage entry with the Windows package and keep the database recovery choices in section 9.6.

## Scope

1. Add `python -m app.launch` with a shared configuration step for `start`, `backup`, `reset-password` and `cli`. Resolve the home, data and configuration folders, handle the three master-key cases and restrict key and token files to the current user.
2. Serialize starts for the same home, reopen the running server and its setup address, and clear the setup token when setup ends or the server stops. Ask before changing an occupied port and retain the selected port. Handle graceful shutdown on Windows and Linux.
3. Set the public URL and web folder, reject a web folder without `index.html`, report explicit origin or secure-cookie mismatches and disable interactive API documentation. Preserve the project version in the packaged metadata endpoint.
4. Use verified SQLite backups for daily and pre-migration copies and for manual backup. Keep seven automatic copies after successful startup, preserve the last good copy on errors, and stop on newer schemas or failed pre-migration backups.
5. Keep launcher messages in a separate English and Simplified Chinese catalog and select the language from the operating system.
6. Bind to loopback by default. Generate the per-start setup token with `secrets.token_urlsafe(32)` only while setup is required. Give it to the server through the environment and keep it in the browser URL fragment. Never print tokens or include secret values in configuration errors.

## Tests required

- Exercise startup, setup, shutdown, shared configuration, key handling, backup and migration on Linux and Windows. Use isolated temporary homes, including paths with spaces and Chinese characters.
- Cover simultaneous starts, stale locks, another user's PID, an occupied port, a failed backup write and an interruption between backup and migration.

## Acceptance criteria

Commit this task file first. Run Ruff lint and format checks, mypy and tests. On Windows, verify a real start, the setup address, a second start, shutdown and restart. Add a Windows CI job for launcher tests and verify CI after opening the PR.

## Out of scope

The Windows package (B8), Docker (B11), screens and backlog edits.
