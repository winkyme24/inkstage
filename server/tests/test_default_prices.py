from datetime import date
from pathlib import Path

import pytest
import yaml

from app.ai.catalogue import line_cost, load_pricing
from app.core.config import SERVER_DIR, Settings


def test_default_prices_cover_exactly_the_presets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INKSTAGE_PRICING_FILE", raising=False)
    settings = Settings(_env_file=None)
    assert settings.pricing_file == SERVER_DIR / "config/pricing.yaml"
    pricing = load_pricing(settings.pricing_file)
    assert pricing.official_prices_as_of == date(2026, 12, 13)
    presets = yaml.safe_load(settings.presets_file.read_text("utf-8"))["presets"]
    assert {
        (provider, model)
        for provider, models in pricing.prices.items()
        for model in models
    } == {
        (preset["provider"], model)
        for preset in presets
        for model in preset["tier_models"].values()
    }
    for rows in pricing.prices.values():
        for units in rows.values():
            assert (line_cost(1, units["token_in"]) or 0) > 0
            assert (line_cost(1, units["token_out"]) or 0) > 0
    assert (
        "token_cache_write"
        not in (pricing.prices["openai_compatible"]["gemini-4-hydrogen"])
    )


@pytest.mark.parametrize(
    ("provider", "model", "in_price", "write_price", "read_price", "out_price"),
    [
        ("anthropic", "claude-haiku-5-5", "0.10", "0.125", "0.01", "0.50"),
        ("anthropic", "claude-opus-5-5", "4.00", "5.00", "0.20", "20.00"),
        ("openai", "gpt-6-luna", "0.10", "0.125", "0.01", "0.50"),
        ("openai", "gpt-6.3-astra", "8.00", "10.00", "0.40", "40.00"),
        ("openai_compatible", "grok-4.7", "2.00", None, "0.50", "6.00"),
    ],
)
def test_default_prices_use_standard_rates(
    provider: str,
    model: str,
    in_price: str,
    write_price: str | None,
    read_price: str,
    out_price: str,
) -> None:
    units = load_pricing(SERVER_DIR / "config/pricing.yaml").prices[provider][model]
    assert units["token_in"] == in_price
    assert units.get("token_cache_write") == write_price
    assert units["token_cache_read"] == read_price
    assert units["token_out"] == out_price


def test_legacy_operator_price_file_is_used_on_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom.yaml"
    custom.write_text(
        'openai:\n  sample-model:\n    token_in: "0.123"\n', encoding="utf-8"
    )
    monkeypatch.setenv("INKSTAGE_PRICING_FILE", str(custom))
    pricing = load_pricing(Settings(_env_file=None).pricing_file)
    assert pricing.prices == {"openai": {"sample-model": {"token_in": "0.123"}}}
    assert pricing.official_prices_as_of is None
