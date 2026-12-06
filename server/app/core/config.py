from pathlib import Path
from typing import Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="INKSTAGE_", env_file=SERVER_DIR / ".env", extra="ignore"
    )

    data_dir: Path = Path("../data")
    database_url: str | None = None
    test_database_url: str | None = None
    default_locale: str = "en"
    supported_locales: tuple[str, ...] = ("en", "zh-CN")

    @model_validator(mode="after")
    def resolve_paths(self) -> Self:
        if not self.data_dir.is_absolute():
            self.data_dir = SERVER_DIR / self.data_dir
        self.data_dir = self.data_dir.resolve()
        if not self.supported_locales or not set(self.supported_locales) <= {
            "en",
            "zh-CN",
        }:
            raise ValueError("Supported locales must be en and/or zh-CN")
        if self.default_locale not in self.supported_locales:
            raise ValueError("Default locale must be supported")
        if self.database_url is None:
            self.database_url = (
                f"sqlite+aiosqlite:///{(self.data_dir / 'inkstage.db').as_posix()}"
            )
        return self

    def prepare_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
