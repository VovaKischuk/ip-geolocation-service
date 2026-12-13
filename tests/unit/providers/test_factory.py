from contextlib import AsyncExitStack
from typing import get_args

import pytest
from pydantic import HttpUrl, ValidationError

from geolocation_service.config import IpApiSettings, ProviderName, Settings
from geolocation_service.providers.factory import build_provider
from geolocation_service.providers.ip_api import IpApiProvider

pytestmark = pytest.mark.anyio


def make_settings(**overrides: object) -> Settings:
    return Settings.model_validate({"_env_file": None, **overrides})


@pytest.mark.parametrize("name", get_args(ProviderName.__value__))
async def test_builds_a_provider_for_every_configurable_name(name: str) -> None:
    async with AsyncExitStack() as resources:
        provider = await build_provider(make_settings(provider=name), resources)

    assert callable(provider.lookup)


async def test_builds_ip_api_provider_from_its_settings() -> None:
    settings = make_settings(
        provider="ip_api",
        ip_api=IpApiSettings(base_url=HttpUrl("http://ip-api.test"), timeout_seconds=2),
    )

    async with AsyncExitStack() as resources:
        provider = await build_provider(settings, resources)

        assert isinstance(provider, IpApiProvider)
        client = provider._client
        assert str(client.base_url) == "http://ip-api.test/"
        assert client.timeout.read == 2

    assert client.is_closed, "resources must be released when the stack exits"


def test_unknown_provider_name_is_rejected_at_startup() -> None:
    with pytest.raises(ValidationError, match="provider"):
        make_settings(provider="no_such_provider")
