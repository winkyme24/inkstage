# Task 076 — Default provider prices

> 中文摘要：为预设中的精确型号提供已核实的官方价格，让费用统计和预算能使用默认价格表。用量与模型密钥页面显示定价日期，并以服务商实际账单为准。

**Review:** coordinator review.

## Scope

- Ship the latest verified official per-million-token USD rates for the exact models in `server/config/presets.yaml`. Record source and date for each model and omit unpublished units.
- Use Standard, short-context, global endpoint rates and the adapters' default cache duration. Record when providers charge a different rate.
- Load the shipped prices by default in the server and Windows package, retaining operator overrides. Display the loaded official pricing date on Usage and Model keys.
- Exercise the price loader and UI with fixtures. No provider requests.

## Rate choices

- Claude uses Global Standard and the default five-minute cache write. Claude Haiku costs more above 100,000 prompt tokens. [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- OpenAI uses Global Standard, short context and the default 30-minute cache write. Very long prompts, Fast mode selected in the provider's project, and regional endpoints can increase the bill. [OpenAI pricing](https://developers.openai.com/api/docs/pricing) and [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)
- DeepSeek uses peak rates, including the cache-miss price for uncached input. Off-peak calls cost less. Grok uses the global rate below 200,000 prompt tokens. Longer prompts and the US regional endpoint cost more. [DeepSeek rates](https://api-docs.deepseek.com/quick_start/pricing/), [Grok rates](https://docs.grok.com/developers/pricing)
- Gemini uses paid Standard with the implicit-cache read rate. Cache writes are scheduled to become billable on January 12, 2027. [Gemini Hydrogen rates](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen)

An operator's file supplies the complete price table. A legacy custom file without an official pricing date suppresses the date in both screens. Missing prices and missing provider usage continue to report as unknown. Existing ledger lines keep the unit prices recorded when they were written.
