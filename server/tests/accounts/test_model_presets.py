import pytest
from httpx import AsyncClient

from .conftest import AccountFactory
from .test_auth import login

PATH = "/api/model-presets"


async def test_model_presets_require_sign_in(client: AsyncClient) -> None:
    response = await client.get(PATH)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.authentication_required"


@pytest.mark.parametrize(
    ("locale", "header", "reasoning_gap"),
    [
        ("en", "zh-CN", "Inkstage uses the model's default reasoning settings."),
        ("zh-CN", "en", "墨台使用模型默认的推理设置。"),
    ],
)
async def test_model_presets_shape_and_locale(
    client: AsyncClient,
    account_factory: AccountFactory,
    locale: str,
    header: str,
    reasoning_gap: str,
) -> None:
    user = await account_factory(locale=locale)
    await login(client, user.email)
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
        assert item["tier_models"]["text.strong"]
        assert reasoning_gap in item["gaps"]
        if name in {"Anthropic", "OpenAI"}:
            assert item["provider"] == name.lower()
            assert item["base_url"] is None
        else:
            assert item["provider"] == "openai_compatible"
            assert item["base_url"].startswith("https://")
    assert presets["xAI Grok"]["tier_models"]["text.fast"] is None
