from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import SERVER_DIR, Settings
from app.core.i18n import load_messages, resolve_locale, translate


def test_default_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DATA_DIR", "DATABASE_URL", "DEFAULT_LOCALE", "SUPPORTED_LOCALES"):
        monkeypatch.delenv(f"INKSTAGE_{key}", raising=False)
    settings = Settings(_env_file=None)
    assert settings.data_dir == (SERVER_DIR / "../data").resolve()
    assert settings.database_url == (
        f"sqlite+aiosqlite:///{settings.data_dir.as_posix()}/inkstage.db"
    )


def test_environment_and_startup_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = tmp_path / "runtime"
    monkeypatch.setenv("INKSTAGE_DATA_DIR", str(directory))
    settings = Settings(_env_file=None)
    assert not directory.exists()
    settings.prepare_data_dir()
    assert directory.is_dir()
    assert settings.data_dir == directory.resolve()


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "en"),
        ("fr", "en"),
        ("ZH-hk", "zh-CN"),
        ("en;q=0.2, zh-TW;q=0.9", "zh-CN"),
        ("zh;q=0,en;q=1", "en"),
        ("zh;q=broken", "en"),
    ],
)
def test_locale(header: str | None, expected: str, settings: Settings) -> None:
    assert resolve_locale(header, settings) == expected


def test_default_locale(settings: Settings) -> None:
    settings.default_locale = "zh-CN"
    assert resolve_locale("fr", settings) == "zh-CN"


def test_locale_keys_and_fallback() -> None:
    messages = load_messages()
    assert messages["en"].keys() == messages["zh-CN"].keys()
    fixture = {"en": {"sample": "Record {record_id}"}, "zh-CN": {}}
    assert translate(fixture, "sample", "zh-CN", {"record_id": 7}) == "Record 7"
    assert translate(fixture, "missing", "zh-CN", {}) == "missing"
    assert translate(fixture, "sample", "en", {}) == "Record {record_id}"


@pytest.mark.parametrize(
    "overrides",
    [
        {"default_locale": "fr"},
        {"supported_locales": ("en", "fr")},
        {"supported_locales": ()},
    ],
)
def test_invalid_locales(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, **overrides)


def test_settings_error_hides_secret_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    setup_token = "example-setup-prefix-00000000000-example-setup-suffix"
    master_keys = "example-master-prefix-00000000000-example-master-suffix"
    monkeypatch.setenv("INKSTAGE_SETUP_TOKEN", setup_token)
    monkeypatch.setenv("INKSTAGE_MASTER_KEYS", master_keys)
    monkeypatch.setenv("INKSTAGE_DEFAULT_LOCALE", "fr")

    with pytest.raises(
        ValidationError, match="Default locale must be supported"
    ) as exc:
        Settings(_env_file=None)

    message = str(exc.value)
    assert "input_value" not in message
    for secret in (setup_token, master_keys):
        assert secret[:20] not in message
        assert secret[-20:] not in message


@pytest.mark.parametrize("token", ["z", "z" * 31])
def test_short_setup_token_invalid_at_startup(
    token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INKSTAGE_SETUP_TOKEN", token)

    with pytest.raises(ValidationError, match="at least 32 characters") as exc:
        Settings(_env_file=None)

    message = str(exc.value)
    assert "setup_token" in message
    assert "input_value" not in message
    assert "zzzz" not in message


def test_setup_token_accepts_32_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "z" * 32
    monkeypatch.setenv("INKSTAGE_SETUP_TOKEN", token)
    assert Settings(_env_file=None).setup_token == token


def test_defaults_without_public_url(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PUBLIC_URL", "COOKIE_SECURE", "ALLOWED_ORIGINS"):
        monkeypatch.delenv(f"INKSTAGE_{name}", raising=False)
    configured = Settings(_env_file=None)
    assert configured.public_origin is None
    assert configured.cookie_secure is True
    assert configured.allowed_origins == ()


def test_explicit_public_url_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", "https://INKSTAGE.EXAMPLE:443/")
    monkeypatch.setenv("INKSTAGE_ALLOWED_ORIGINS", '["http://localhost:5173"]')
    monkeypatch.setenv("INKSTAGE_COOKIE_SECURE", "false")
    monkeypatch.setenv("INKSTAGE_WEB_DIR", "../web/dist")
    configured = Settings(_env_file=None)
    assert configured.public_origin == "https://inkstage.example"
    assert configured.allowed_origins == ("http://localhost:5173",)
    assert configured.cookie_secure is False
    assert configured.web_dir == (SERVER_DIR / "../web/dist").resolve()

    monkeypatch.setenv("INKSTAGE_ALLOWED_ORIGINS", "[]")
    assert Settings(_env_file=None).allowed_origins == ()


def test_empty_environment_uses_public_url_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("PUBLIC_URL", "ALLOWED_ORIGINS", "COOKIE_SECURE", "SETUP_TOKEN"):
        monkeypatch.setenv(f"INKSTAGE_{name}", "")
    configured = Settings(_env_file=None)
    assert configured.public_origin is None
    assert configured.setup_token is None
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", "http://inkstage.example")
    configured = Settings(_env_file=None)
    assert configured.allowed_origins == ("http://inkstage.example",)
    assert configured.cookie_secure is False


def test_empty_environment_preserves_dotenv_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dotenv = tmp_path / "settings.env"
    dotenv.write_text("INKSTAGE_ALLOW_PRIVATE_BASE_URLS=true\n", encoding="utf-8")
    monkeypatch.setenv("INKSTAGE_ALLOW_PRIVATE_BASE_URLS", "")
    assert Settings(_env_file=dotenv).allow_private_base_urls is True


@pytest.mark.parametrize(
    "url",
    [
        "inkstage.example",
        "ftp://inkstage.example",
        "https://account@inkstage.example",
        "https://inkstage.example/subpath",
        "https://inkstage.example/?sample",
        "https://inkstage.example/#sample",
    ],
)
def test_invalid_public_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("INKSTAGE_PUBLIC_URL", url)
    with pytest.raises(ValueError, match="public_url"):
        Settings(_env_file=None)
