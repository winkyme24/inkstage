from pathlib import Path
from typing import Annotated, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.ai.catalogue import Provider
from app.core.errors import AppError
from app.core.net import validate_outbound_url_offline

ModelId = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^\S+$")]


class PresetTierModels(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fast: ModelId | None = Field(default=None, alias="text.fast")
    strong: ModelId | None = Field(default=None, alias="text.strong")


class ModelPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    provider: Provider
    base_url: str | None = Field(default=None, max_length=2048)
    tier_models: PresetTierModels
    gaps: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_base_url(self) -> Self:
        if (self.provider == "openai_compatible") != (self.base_url is not None):
            raise ValueError("A base URL is required only for compatible providers")
        return self


class PresetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    presets: tuple[ModelPreset, ...]


def load_presets(
    path: Path, messages: dict[str, dict[str, str]], *, allow_private: bool
) -> tuple[ModelPreset, ...]:
    try:
        config = PresetConfig.model_validate(yaml.safe_load(path.read_text("utf-8")))
        names: set[str] = set()
        for preset in config.presets:
            name = preset.name.casefold()
            if name in names:
                raise ValueError("Duplicate preset name")
            names.add(name)
            if preset.base_url is not None:
                validate_outbound_url_offline(
                    preset.base_url, allow_private=allow_private
                )
            for key in preset.gaps:
                if not key.startswith("model_presets.") or any(
                    key not in locale for locale in messages.values()
                ):
                    raise ValueError("Unknown preset gap translation key")
        return config.presets
    except (OSError, yaml.YAMLError, ValueError, AppError):
        raise ValueError("Invalid model presets: check INKSTAGE_PRESETS_FILE") from None
