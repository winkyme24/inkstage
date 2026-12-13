# Task 076 — Default provider prices

> 中文摘要：为预设中的精确型号提供已核实的官方价格，让费用统计和预算能使用默认价格表。用量与模型密钥页面显示定价日期，并以服务商实际账单为准。

**Review:** coordinator review.

## Scope

- Ship the latest verified official per-million-token USD rates for the exact models in `server/config/presets.yaml`. Record source and date for each model and omit unpublished units.
- Use rates that cover higher applicable text tiers where one per-model rate must represent multiple tiers. Record the choices and pricing limitations.
- Load the shipped prices by default in the server and Windows package, retaining operator overrides. Display the loaded official pricing date on Usage and Model keys.
- Exercise the price loader and UI with fixtures. No provider requests.

## Rate choices

- Claude Haiku uses the rate above 100,000 prompt tokens. Both Claude models use the one-hour write price for the combined cache-write unit. The adapter uses Global Standard and does not request Fast mode, US-only inference, or Batch. [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- OpenAI uses long-context Fast and 12-hour write rates. The adapter leaves `service_tier` at the API default, so an OpenAI project can select Fast without changing an Inkstage request. The adapter uses the global endpoint. Standard, short context, Batch, Flex and discounted background processing may cost less. [Fast rates](https://openai.com/api-fast-mode/), [Responses service tier](https://developers.openai.com/api/reference/resources/responses/methods/create)
- DeepSeek uses peak rates, including the cache-miss price for uncached input. Grok uses the US regional rate at 200,000 prompt tokens or more. A compatible credential can use the US regional endpoint. Its global endpoint and Batch tier cost less, and the adapter does not request Priority Processing. [DeepSeek rates](https://api-docs.deepseek.com/quick_start/pricing/), [Grok rates](https://docs.grok.com/developers/pricing)
- Gemini uses paid Standard with the implicit-cache read rate. The adapter does not request Priority, Flex or Batch. The announced January 2027 cache-write rate is outside this snapshot. [Gemini Hydrogen rates](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen)

An operator's file supplies the complete price table. A legacy custom file without an official pricing date suppresses the date in both screens. Missing prices and missing provider usage continue to report as unknown. Existing ledger lines keep the unit prices recorded when they were written.
