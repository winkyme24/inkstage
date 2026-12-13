# Task 076 — Default provider prices

> 中文摘要：为预设中的精确型号提供已核实的官方价格，让费用统计和预算能使用默认价格表。用量与模型密钥页面显示定价日期，并以服务商实际账单为准。

**Review:** coordinator review.

## Scope

- Ship the latest verified official per-million-token USD rates for the exact models in `server/config/presets.yaml`. Record source and date for each model and omit unpublished units.
- Use rates that cover higher applicable text tiers where one per-model rate must represent multiple tiers. Record the choices and pricing limitations.
- Load the shipped prices by default in the server and Windows package, retaining operator overrides. Display the loaded official pricing date on Usage and Model keys.
- Exercise the price loader and UI with fixtures. No provider requests.
