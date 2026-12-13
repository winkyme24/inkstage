# Task 026 — Provider presets

> 中文摘要：服务端启动时读取并校验模型供应商预设。登录用户可查看建议的接口地址、快速和高质量模型，以及兼容性限制。自托管者可指定自己的预设文件。

**Design:** B6 and G4 in [frontend design](../design/frontend.md), sections 4.5, 7 and 13. See also [Provider presets](backlog.md#provider-presets).

**Review:** coordinator review, then architect final review (credentials, outbound URLs).

## Scope

1. Load and validate `server/config/presets.yaml` at startup. Support an operator-configured file path and keep the loaded data read-only. Apply the credential base URL checks that can run without DNS or network access. Credential save and call-time checks still apply to URLs taken from a preset.
2. Serve `GET /api/model-presets` to signed-in users. Return the name, provider, optional base URL, suggested model IDs by tier, and known gaps translated into the user's locale.
3. Ship Anthropic, OpenAI, DeepSeek, xAI Grok and Google Gemini presets. Use the OpenAI-compatible Chat Completions adapter for the last three. Verify addresses and model IDs in official provider documentation and leave any unconfirmed suggestion empty.

## Tests required

- Reject an invalid URL, unknown provider, price field and duplicate preset names. Verify startup validation runs without DNS or network access.
- Check the response shape, sign-in requirement, and both locales. Register the route in the route-completeness suite.

## Acceptance criteria

Run Ruff lint and format checks, mypy and tests before opening the PR. CI passes on SQLite and PostgreSQL. Link the official references and dates consulted in the PR.

## Out of scope

UI, native adapters for the compatible providers, routing changes, and pricing.
