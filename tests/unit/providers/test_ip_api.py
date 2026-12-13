from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from geolocation_service.domain.errors import (
    GeolocationNotFoundError,
    InvalidIpAddressError,
    NonPublicIpAddressError,
    UpstreamError,
    UpstreamRateLimitedError,
)
from geolocation_service.domain.models import IPAddress
from geolocation_service.providers.ip_api import IpApiProvider
from tests.conftest import GOOGLE_DNS_PAYLOAD, IP_API_URL
from tests.unit.providers.contract import GOOGLE_DNS, GeolocationProviderContract

pytestmark = pytest.mark.anyio


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(name="clock")
def clock_fixture() -> FakeClock:
    return FakeClock()


@pytest.fixture(name="provider")
async def provider_fixture(clock: FakeClock) -> AsyncIterator[IpApiProvider]:
    async with httpx.AsyncClient(base_url=IP_API_URL) as client:
        yield IpApiProvider(client, clock=clock)


class IpApiScenarios:
    """Contract scenarios, played by mocking ip-api.com's HTTP responses."""

    def __init__(self, router: respx.MockRouter) -> None:
        self._router = router

    def _route(self, ip: IPAddress) -> respx.Route:
        return self._router.get(f"/json/{ip}")

    def knows_location_of(self, ip: IPAddress) -> None:
        self._route(ip).respond(json=GOOGLE_DNS_PAYLOAD)

    def has_no_data_for(self, ip: IPAddress) -> None:
        self._route(ip).respond(json={"status": "fail", "message": "no data"})

    def is_rate_limited(self, ip: IPAddress, retry_after_seconds: int) -> None:
        self._route(ip).respond(429, headers={"X-Rl": "0", "X-Ttl": str(retry_after_seconds)})

    def times_out(self, ip: IPAddress) -> None:
        self._route(ip).mock(side_effect=httpx.ReadTimeout("timed out"))

    def is_unreachable(self, ip: IPAddress) -> None:
        self._route(ip).mock(side_effect=httpx.ConnectError("connection refused"))

    def returns_unusable_data(self, ip: IPAddress) -> None:
        self._route(ip).respond(200, text="<html>not json</html>")


@pytest.fixture(name="upstream")
def upstream_fixture(ip_api: respx.MockRouter) -> IpApiScenarios:
    return IpApiScenarios(ip_api)


class TestIpApiProviderContract(GeolocationProviderContract):
    """ip-api.com behaves like every other provider."""


# ip-api.com specifics: payload mapping, failure messages and quota tracking.


async def test_maps_successful_response_to_geolocation(
    provider: IpApiProvider, ip_api: respx.MockRouter
) -> None:
    ip_api.get("/json/8.8.8.8").respond(json=GOOGLE_DNS_PAYLOAD)

    result = await provider.lookup(GOOGLE_DNS)

    assert result.model_dump() == {
        "ip_address": "8.8.8.8",
        "ip_version": 4,
        "location": {
            "country": {"code": "US", "name": "United States"},
            "region": {"code": "VA", "name": "Virginia"},
            "city": "Ashburn",
            "postal_code": "20149",
            "coordinates": {"latitude": 39.03, "longitude": -77.5},
            "timezone": "America/New_York",
        },
        "network": {
            "isp": "Google LLC",
            "organization": "Google Public DNS",
            "autonomous_system": {"number": 15169, "name": "Google LLC"},
        },
    }


async def test_requests_only_the_fields_it_maps(
    provider: IpApiProvider, ip_api: respx.MockRouter
) -> None:
    route = ip_api.get("/json/8.8.8.8").respond(json=GOOGLE_DNS_PAYLOAD)

    await provider.lookup(GOOGLE_DNS)

    fields = route.calls.last.request.url.params["fields"].split(",")
    assert set(fields) == {"status", "message", *GOOGLE_DNS_PAYLOAD} - {"query"}


async def test_returns_null_for_fields_the_upstream_left_empty(
    provider: IpApiProvider, ip_api: respx.MockRouter
) -> None:
    sparse = {
        "status": "success",
        "country": "United States",
        "countryCode": "US",
        "region": "",
        "regionName": "",
        "city": "",
        "zip": "",
        "lat": 37.751,
        "lon": -97.822,
        "timezone": "",
        "isp": "",
        "org": "",
        "as": "",
    }
    ip_api.get("/json/8.8.8.8").respond(json=sparse)

    result = await provider.lookup(GOOGLE_DNS)

    assert result.location.region is None
    assert result.location.city is None
    assert result.location.postal_code is None
    assert result.location.timezone is None
    assert result.network.isp is None
    assert result.network.autonomous_system is None


@pytest.mark.parametrize(
    ("as_field", "expected_number", "expected_name"),
    [
        ("AS15169 Google LLC", 15169, "Google LLC"),
        ("AS64512", 64512, None),
    ],
)
async def test_parses_autonomous_system(
    provider: IpApiProvider,
    ip_api: respx.MockRouter,
    as_field: str,
    expected_number: int,
    expected_name: str | None,
) -> None:
    ip_api.get("/json/8.8.8.8").respond(json={**GOOGLE_DNS_PAYLOAD, "as": as_field})

    result = await provider.lookup(GOOGLE_DNS)

    assert result.network.autonomous_system is not None
    assert result.network.autonomous_system.number == expected_number
    assert result.network.autonomous_system.name == expected_name


@pytest.mark.parametrize(
    ("message", "expected_error"),
    [
        ("private range", NonPublicIpAddressError),
        ("reserved range", NonPublicIpAddressError),
        ("invalid query", InvalidIpAddressError),
        ("some new failure", GeolocationNotFoundError),
        (None, GeolocationNotFoundError),
    ],
)
async def test_maps_upstream_failure_messages_to_errors(
    provider: IpApiProvider,
    ip_api: respx.MockRouter,
    message: str | None,
    expected_error: type[Exception],
) -> None:
    ip_api.get("/json/8.8.8.8").respond(json={"status": "fail", "message": message})

    with pytest.raises(expected_error):
        await provider.lookup(GOOGLE_DNS)


@pytest.mark.parametrize("headers", [{}, {"X-Ttl": "soon"}], ids=["missing-ttl", "malformed-ttl"])
async def test_rate_limit_without_usable_ttl_uses_default_retry_after(
    provider: IpApiProvider, ip_api: respx.MockRouter, headers: dict[str, str]
) -> None:
    ip_api.get("/json/8.8.8.8").respond(429, headers=headers)

    with pytest.raises(UpstreamRateLimitedError) as exc_info:
        await provider.lookup(GOOGLE_DNS)

    assert exc_info.value.retry_after_seconds == 60


async def test_stops_calling_upstream_once_quota_is_used_up(
    provider: IpApiProvider, ip_api: respx.MockRouter, clock: FakeClock
) -> None:
    route = ip_api.get("/json/8.8.8.8").respond(
        json=GOOGLE_DNS_PAYLOAD, headers={"X-Rl": "0", "X-Ttl": "30"}
    )
    await provider.lookup(GOOGLE_DNS)  # the last request in the quota window succeeds

    clock.now += 10
    with pytest.raises(UpstreamRateLimitedError) as exc_info:
        await provider.lookup(GOOGLE_DNS)

    assert exc_info.value.retry_after_seconds == 20
    assert route.call_count == 1


async def test_resumes_calling_upstream_after_quota_resets(
    provider: IpApiProvider, ip_api: respx.MockRouter, clock: FakeClock
) -> None:
    route = ip_api.get("/json/8.8.8.8").respond(
        json=GOOGLE_DNS_PAYLOAD, headers={"X-Rl": "0", "X-Ttl": "30"}
    )
    await provider.lookup(GOOGLE_DNS)

    clock.now += 30
    await provider.lookup(GOOGLE_DNS)

    assert route.call_count == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json={"unexpected": "shape"}),
        httpx.Response(200, json={**GOOGLE_DNS_PAYLOAD, "lat": 500}),
    ],
    ids=["server-error", "not-json", "unknown-shape", "out-of-range-latitude"],
)
async def test_unusable_upstream_response_raises_upstream_error(
    provider: IpApiProvider, ip_api: respx.MockRouter, response: httpx.Response
) -> None:
    ip_api.get("/json/8.8.8.8").mock(return_value=response)

    with pytest.raises(UpstreamError):
        await provider.lookup(GOOGLE_DNS)
