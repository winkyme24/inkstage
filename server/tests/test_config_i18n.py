from pathlib import Path

import pytest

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
