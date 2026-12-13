# Task 075 — Outbound provider proxy

> 中文摘要：让作者在 Windows 启动器中设置模型请求使用的代理。启用后，官方及兼容服务均由代理连接。保留目标地址检查和 TLS 校验，明确提示代理错误与密钥错误。

**Review:** coordinator review, then architect final review.

## Scope

- Implement G15 and B10 with one explicit `INKSTAGE_OUTBOUND_PROXY` setting. The launcher reads and writes `outbound_proxy` in `launch.toml`.
- Use the proxy for all provider requests and key tests. Keep implicit environment proxies disabled. Preserve direct IP pinning when the explicit setting is absent.
- In proxy mode enforce HTTPS and reject private IP literals and local hostnames. Let the selected proxy resolve public hostnames, explain the resulting change in protection, and report proxy failures separately from provider authentication failures.
- Test with fake transports and local proxy fixtures. No provider calls are required.
