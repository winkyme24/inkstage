from pathlib import Path
from typing import Literal, Self

from pydantic import Field, HttpUrl, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_MODULE_ROOT = Path(__file__).resolve().parents[2]
# In the portable package, modules are imported from a ZIP beside the resources.
SERVER_DIR = _MODULE_ROOT.parent if _MODULE_ROOT.is_file() else _MODULE_ROOT
type Locale = Literal["en", "zh-CN"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="INKSTAGE_",
        env_file=SERVER_DIR / ".env",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    data_dir: Path = Path("../data")
    database_url: str | None = None
    test_database_url: str | None = None
    default_locale: str = "en"
    supported_locales: tuple[str, ...] = ("en", "zh-CN")
    ai_timeout_seconds: float = Field(default=300, gt=0, allow_inf_nan=False)
    dns_timeout_seconds: float = Field(default=5, gt=0, allow_inf_nan=False)
    action_stale_minutes: int = Field(default=60, ge=1)
    models_file: Path = Path("config/models.example.yaml")
    pricing_file: Path = Path("config/pricing.yaml")
    presets_file: Path = Path("config/presets.yaml")
    web_dir: Path | None = None
    docs_enabled: bool = True
    public_url: HttpUrl | None = None
    local_network: bool = False
    cookie_secure: bool = True
    master_keys: str | None = Field(default=None, repr=False)
    setup_token: str | None = Field(
        default=None, min_length=32, repr=False, exclude=True
    )
    allow_private_base_urls: bool = False
    outbound_proxy: HttpUrl | None = Field(default=None, repr=False, exclude=True)
    session_ttl_days: int = Field(default=30, ge=1)
    login_max_failures: int = Field(default=5, ge=1)
    allowed_origins: tuple[str, ...] = ()
    policy_file: Path = SERVER_DIR / "config/policy.yaml"
    argon2_time_cost: int = Field(default=3, ge=1)
    argon2_memory_cost: int = Field(default=65536, ge=8)
    argon2_parallelism: int = Field(default=4, ge=1)

    @field_validator("public_url")
    @classmethod
    def validate_public_url(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None and (
            url.username is not None
            or url.password is not None
            or url.path != "/"
            or url.query is not None
            or url.fragment is not None
        ):
            raise ValueError("Public URL must be an HTTP or HTTPS origin")
        return url

    @field_validator("outbound_proxy")
    @classmethod
    def validate_outbound_proxy(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None and (
            url.path != "/"
            or url.query is not None
            or url.fragment is not None
            or url.port == 0
        ):
            raise ValueError("Outbound proxy must be an HTTP or HTTPS proxy origin")
        return url

    @property
    def public_origin(self) -> str | None:
        return str(self.public_url).removesuffix("/") if self.public_url else None

    @model_validator(mode="after")
    def resolve_paths(self) -> Self:
        supplied = self.model_fields_set.copy()
        if self.argon2_memory_cost < 8 * self.argon2_parallelism:
            raise ValueError("Argon2 memory must be at least eight times parallelism")
        self.models_file = (SERVER_DIR / self.models_file).resolve()
        self.pricing_file = (SERVER_DIR / self.pricing_file).resolve()
        self.presets_file = (SERVER_DIR / self.presets_file).resolve()
        if self.web_dir is not None:
            self.web_dir = (SERVER_DIR / self.web_dir).resolve()
        if self.public_url is not None:
            if "allowed_origins" not in self.model_fields_set:
                origin = self.public_origin
                assert origin is not None
                self.allowed_origins = (origin,)
            if "cookie_secure" not in self.model_fields_set:
                self.cookie_secure = self.public_url.scheme == "https"
        if not self.policy_file.is_absolute():
            self.policy_file = SERVER_DIR / self.policy_file
        self.policy_file = self.policy_file.resolve()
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
        # Derived values should not appear as explicit configuration overrides.
        self.__pydantic_fields_set__ = supplied
        return self

    def prepare_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
