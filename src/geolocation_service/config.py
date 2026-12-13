from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Names accepted by GEO_PROVIDER. Adding a provider starts here; mypy then
# points at every place that must handle the new name (see providers/factory.py).
type ProviderName = Literal["ip_api"]


class IpApiSettings(BaseModel):
    """Settings for ip-api.com (`GEO_IP_API__*`)."""

    base_url: HttpUrl = HttpUrl("http://ip-api.com")
    timeout_seconds: float = Field(default=5.0, gt=0)


class Settings(BaseSettings):
    """Runtime configuration, read from `GEO_*` environment variables or a `.env` file.

    Each provider owns a nested settings block, set with a double underscore:
    `GEO_IP_API__TIMEOUT_SECONDS=2`.
    """

    model_config = SettingsConfigDict(
        env_prefix="GEO_", env_nested_delimiter="__", env_file=".env", extra="ignore"
    )

    provider: ProviderName = "ip_api"
    ip_api: IpApiSettings = IpApiSettings()

    trusted_proxies: Annotated[list[str], NoDecode] = Field(
        default=["127.0.0.1"],
        description=(
            "Peers allowed to set X-Forwarded-For, as a comma-separated list of IPs or CIDRs."
        ),
    )
    log_level: str = "INFO"

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
