"""Builds the configured geolocation provider together with the resources it needs.

Providers need different resources: an HTTP client for a web API, an open file for
a local database. The factory creates them and registers their cleanup on an
`AsyncExitStack` owned by the application lifespan, so everything a provider opens
is closed on shutdown, whatever it is.

To add a provider, see "Adding a geolocation provider" in README.md.
"""

import logging
from contextlib import AsyncExitStack
from typing import assert_never

import httpx

from geolocation_service.config import IpApiSettings, Settings
from geolocation_service.domain.ports import GeolocationProvider
from geolocation_service.providers.ip_api import IpApiProvider

logger = logging.getLogger(__name__)

USER_AGENT = "geolocation-service/1.0"


async def build_provider(settings: Settings, resources: AsyncExitStack) -> GeolocationProvider:
    """Create the provider selected by `settings.provider`."""
    logger.info("Using geolocation provider %r", settings.provider)
    match settings.provider:
        case "ip_api":
            return await _build_ip_api(settings.ip_api, resources)
        case unreachable:
            # mypy reports an error here when a name is added to ProviderName
            # without a matching case, so a provider can't be half-registered.
            assert_never(unreachable)


async def _build_ip_api(settings: IpApiSettings, resources: AsyncExitStack) -> IpApiProvider:
    client = await resources.enter_async_context(
        httpx.AsyncClient(
            base_url=str(settings.base_url),
            timeout=settings.timeout_seconds,
            headers={"User-Agent": USER_AGENT},
        )
    )
    return IpApiProvider(client)
