"""Behavior every GeolocationProvider must have, whatever its data source.

To test a new provider, subclass `GeolocationProviderContract` in a `test_*.py`
module and provide two fixtures there:

- `provider`: the provider under test.
- `upstream`: an `UpstreamScenarios` that makes the data source behave a certain
  way (for an HTTP API, by mocking its responses).

The provider then inherits every test below. Provider-specific details, such as
how a vendor's fields are parsed, belong in additional tests in that module.
A scenario that can't happen for a source (a local database never times out)
calls `pytest.skip` with the reason.
"""

from ipaddress import IPv4Address, ip_address
from typing import Protocol

import pytest

from geolocation_service.domain.errors import (
    GeolocationNotFoundError,
    UpstreamError,
    UpstreamRateLimitedError,
    UpstreamTimeoutError,
)
from geolocation_service.domain.models import IPAddress
from geolocation_service.domain.ports import GeolocationProvider

GOOGLE_DNS: IPv4Address = IPv4Address("8.8.8.8")


class UpstreamScenarios(Protocol):
    """Arranges how the data source answers a lookup of `ip`."""

    def knows_location_of(self, ip: IPAddress) -> None:
        """Answer with full data: country US, a city and coordinates."""
        ...

    def has_no_data_for(self, ip: IPAddress) -> None: ...

    def is_rate_limited(self, ip: IPAddress, retry_after_seconds: int) -> None: ...

    def times_out(self, ip: IPAddress) -> None: ...

    def is_unreachable(self, ip: IPAddress) -> None: ...

    def returns_unusable_data(self, ip: IPAddress) -> None: ...


@pytest.mark.anyio
class GeolocationProviderContract:
    async def test_returns_geolocation_of_the_requested_address(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.knows_location_of(GOOGLE_DNS)

        result = await provider.lookup(GOOGLE_DNS)

        assert result.ip_address == str(GOOGLE_DNS)
        assert result.ip_version == 4
        assert result.location.country is not None
        assert result.location.country.code == "US"
        assert result.location.coordinates is not None

    async def test_reports_ipv6_addresses_as_version_6(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        ipv6 = ip_address("2001:4860:4860::8888")
        upstream.knows_location_of(ipv6)

        result = await provider.lookup(ipv6)

        assert result.ip_address == str(ipv6)
        assert result.ip_version == 6

    async def test_missing_data_raises_not_found(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.has_no_data_for(GOOGLE_DNS)

        with pytest.raises(GeolocationNotFoundError):
            await provider.lookup(GOOGLE_DNS)

    async def test_rate_limit_raises_with_retry_after(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.is_rate_limited(GOOGLE_DNS, retry_after_seconds=42)

        with pytest.raises(UpstreamRateLimitedError) as exc_info:
            await provider.lookup(GOOGLE_DNS)

        assert exc_info.value.retry_after_seconds == 42

    async def test_timeout_raises_upstream_timeout(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.times_out(GOOGLE_DNS)

        with pytest.raises(UpstreamTimeoutError):
            await provider.lookup(GOOGLE_DNS)

    async def test_unreachable_source_raises_upstream_error(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.is_unreachable(GOOGLE_DNS)

        with pytest.raises(UpstreamError):
            await provider.lookup(GOOGLE_DNS)

    async def test_unusable_data_raises_upstream_error(
        self, provider: GeolocationProvider, upstream: UpstreamScenarios
    ) -> None:
        upstream.returns_unusable_data(GOOGLE_DNS)

        with pytest.raises(UpstreamError):
            await provider.lookup(GOOGLE_DNS)
