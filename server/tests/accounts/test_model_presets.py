import pytest
from httpx import AsyncClient

from tests.test_identities import login

from .conftest import AccountFactory

PATH = "/api/model-presets"


async def test_model_presets_require_sign_in(client: AsyncClient) -> None:
    response = await client.get(PATH)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.authentication_required"


@pytest.mark.parametrize(
    ("locale", "header", "usage_gap", "grok_gap", "gemini_gap"),
    [
        (
            "en",
            "zh-CN",
            "If the provider leaves out usage, Inkstage can't show the cost.",
            "Both choices use Grok 4.7. The fast and strong rates are the same.",
            "If you switch to Gemini Neon, you'll need Google's paid tier.",
        ),
        (
            "zh-CN",
            "en",
            "如果供应商没有提供用量，墨台就无法显示费用。",
            "快速和高质量都使用 Grok 4.7。用量相同时，两者的费用一样。",
            "如果换用 Gemini Neon，需要开通 Google 的付费档位。",
        ),
    ],
)
async def test_model_presets_shape_and_locale(
    client: AsyncClient,
    account_factory: AccountFactory,
    locale: str,
    header: str,
    usage_gap: str,
    grok_gap: str,
    gemini_gap: str,
) -> None:
    user = await account_factory(locale=locale)
    await login(client, user.id)
    response = await client.get(PATH, headers={"Accept-Language": header})
    assert response.status_code == 200
    presets = {item["name"]: item for item in response.json()}
    assert set(presets) == {
        "Anthropic",
        "OpenAI",
        "DeepSeek",
        "xAI Grok",
        "Google Gemini",
    }
    for name, item in presets.items():
        assert set(item) == {"name", "provider", "base_url", "tier_models", "gaps"}
        assert set(item["tier_models"]) == {"text.fast", "text.strong"}
        assert item["tier_models"]["text.fast"]
        assert item["tier_models"]["text.strong"]
        assert usage_gap in item["gaps"]
        if name in {"Anthropic", "OpenAI"}:
            assert item["provider"] == name.lower()
            assert item["base_url"] is None
        else:
            assert item["provider"] == "openai_compatible"
            assert item["base_url"].startswith("https://")
    for name in ("xAI Grok", "Google Gemini"):
        tiers = presets[name]["tier_models"]
        assert tiers["text.fast"] == tiers["text.strong"]
    assert grok_gap in presets["xAI Grok"]["gaps"]
    assert gemini_gap in presets["Google Gemini"]["gaps"]
