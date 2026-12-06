import json
from pathlib import Path

from app.core.config import Settings

LOCALES_DIR = Path(__file__).resolve().parents[1] / "locales"


def load_messages() -> dict[str, dict[str, str]]:
    messages: dict[str, dict[str, str]] = {}
    for locale in ("en", "zh-CN"):
        content = json.loads((LOCALES_DIR / f"{locale}.json").read_text("utf-8"))
        if not isinstance(content, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in content.items()
        ):
            raise ValueError("Locale files must contain string mappings")
        messages[locale] = content
    return messages


def resolve_locale(header: str | None, settings: Settings) -> str:
    preferences: list[tuple[float, str]] = []
    for entry in (header or "").split(","):
        tag, *parameters = entry.strip().split(";")
        quality = 1.0
        for parameter in parameters:
            name, separator, value = parameter.strip().partition("=")
            if name.lower() == "q" and separator:
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        if not 0 < quality <= 1:
            continue
        tag = tag.lower()
        locale = (
            "zh-CN"
            if tag.startswith("zh")
            else ("en" if tag == "en" or tag.startswith("en-") else tag)
        )
        preferences.append((quality, locale))
    for _, locale in sorted(preferences, key=lambda item: item[0], reverse=True):
        if locale in settings.supported_locales:
            return locale
    return settings.default_locale


class MissingParams(dict[str, object]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def translate(
    messages: dict[str, dict[str, str]],
    code: str,
    locale: str,
    params: dict[str, object],
) -> str:
    template = messages.get(locale, {}).get(code, messages["en"].get(code, code))
    return template.format_map(MissingParams(params))
