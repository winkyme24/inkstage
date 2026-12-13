import asyncio
from pathlib import Path

import pytest

from app.ai.presets import load_presets
from app.core.config import Settings
from app.core.i18n import load_messages
from app.main import create_app

SAMPLE = """\
presets:
  - name: Sample
    provider: openai_compatible
    base_url: https://models.example.test/v1
    tier_models:
      text.fast: invented-model
"""


@pytest.mark.parametrize(
    "content",
    [
        SAMPLE.replace(
            "https://models.example.test/v1", "http://models.example.test/v1"
        ),
        SAMPLE.replace("models.example.test", "127.0.0.1"),
        SAMPLE.replace("models.example.test", "localhost"),
        SAMPLE.replace("models.example.test", "models.LOCALHOST."),
        SAMPLE.replace("models.example.test", "localhost.localdomain"),
        SAMPLE.replace("models.example.test", "127.1"),
        SAMPLE.replace("models.example.test", "2130706433"),
        SAMPLE.replace("models.example.test", "[fe80::1]"),
        SAMPLE.replace("openai_compatible", "unknown_provider"),
        SAMPLE.replace("openai_compatible", "openai"),
        SAMPLE.replace("    base_url: https://models.example.test/v1\n", ""),
        SAMPLE + "    price: '1.00'\n",
        SAMPLE + SAMPLE.removeprefix("presets:\n").replace("Sample", "sample"),
        SAMPLE + "    gaps: [model_presets.untranslated]\n",
    ],
)
def test_invalid_presets_file(content: str, tmp_path: Path) -> None:
    path = tmp_path / "presets.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="INKSTAGE_PRESETS_FILE"):
        load_presets(path, load_messages(), allow_private=False)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "127.1"])
def test_presets_accept_configured_private_url(tmp_path: Path, host: str) -> None:
    path = tmp_path / "presets.yaml"
    url = f"http://{host}:8000/v1"
    path.write_text(
        SAMPLE.replace("https://models.example.test/v1", url), encoding="utf-8"
    )
    (preset,) = load_presets(path, load_messages(), allow_private=True)
    assert preset.base_url == url
    assert preset.tier_models.strong is None


async def test_startup_loads_override_without_dns(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "operator-presets.yaml"
    path.write_text(SAMPLE, encoding="utf-8")
    monkeypatch.setenv("INKSTAGE_PRESETS_FILE", str(path))
    settings.presets_file = Settings(_env_file=None).presets_file
    # PostgreSQL fixture connections can need DNS. Use SQLite for this check.
    settings.database_url = (
        f"sqlite+aiosqlite:///{(tmp_path / 'offline.db').as_posix()}"
    )

    async def unexpected_dns(*args: object, **kwargs: object) -> None:
        pytest.fail("Preset loading must not resolve hostnames")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unexpected_dns)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        (preset,) = app.state.model_presets
        assert preset.name == "Sample"
        path.write_text("presets: []\n", encoding="utf-8")
        assert app.state.model_presets == (preset,)
    async with app.router.lifespan_context(app):
        assert app.state.model_presets == ()

    path.write_text(SAMPLE + "    price: '1.00'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="INKSTAGE_PRESETS_FILE"):
        async with app.router.lifespan_context(app):
            pytest.fail("An invalid presets file must prevent startup")
