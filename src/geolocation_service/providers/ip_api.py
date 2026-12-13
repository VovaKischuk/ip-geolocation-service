"""Client for the ip-api.com JSON API (https://ip-api.com/docs/api:json)."""

import logging
import re
import time
from collections.abc import Callable
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from geolocation_service.domain.errors import (
    GeolocationError,
    GeolocationNotFoundError,
    InvalidIpAddressError,
    NonPublicIpAddressError,
    UpstreamError,
    UpstreamRateLimitedError,
    UpstreamTimeoutError,
)
from geolocation_service.domain.models import (
    AutonomousSystem,
    Coordinates,
    Country,
    Geolocation,
    IPAddress,
    Location,
    Network,
    Region,
)

logger = logging.getLogger(__name__)

# Request only the fields we map, which keeps responses small.
_FIELDS = (
    "status,message,country,countryCode,region,regionName,city,zip,lat,lon,timezone,isp,org,as"
)
_AS_PATTERN = re.compile(r"^AS(?P<number>\d+)\s*(?P<name>.*)$")
# ip-api.com sends the remaining quota in X-Rl and the seconds until it resets in X-Ttl.
_DEFAULT_RETRY_AFTER_SECONDS = 60
_UNEXPECTED_RESPONSE = "The geolocation provider returned an unexpected response."


class _IpApiResponse(BaseModel):
    status: Literal["success", "fail"]
    message: str | None = None
    country: str | None = None
    country_code: str | None = Field(default=None, alias="countryCode")
    region: str | None = None
    region_name: str | None = Field(default=None, alias="regionName")
    city: str | None = None
    zip: str | None = None
    lat: float | None = None
    lon: float | None = None
    timezone: str | None = None
    isp: str | None = None
    org: str | None = None
    autonomous_system: str | None = Field(default=None, alias="as")

    @field_validator("*", mode="before")
    @classmethod
    def _empty_string_to_none(cls, value: object) -> object:
        # ip-api.com sends "" for fields it has no data for.
        return None if value == "" else value


class IpApiProvider:
    """Looks up IP addresses with ip-api.com.

    ip-api.com blocks callers that keep sending requests after the quota is used
    up, so the provider remembers when the quota resets and fails fast until then.
    This state is per process: one instance must be shared across requests.
    """

    def __init__(
        self, client: httpx.AsyncClient, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._client = client
        self._clock = clock
        self._quota_resets_at = 0.0

    async def lookup(self, ip: IPAddress) -> Geolocation:
        self._raise_if_quota_exhausted()
        response = await self._send(ip)
        self._track_quota(response)

        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise UpstreamRateLimitedError(self._seconds_until_reset())
        if response.status_code != httpx.codes.OK:
            logger.warning("ip-api.com returned HTTP %s", response.status_code)
            raise UpstreamError(_UNEXPECTED_RESPONSE)

        try:
            payload = _IpApiResponse.model_validate(response.json())
            if payload.status == "fail":
                raise _failure_to_error(ip, payload.message)
            return _to_geolocation(ip, payload)
        except (ValueError, ValidationError) as exc:
            # Not JSON, not the documented shape, or values outside valid ranges.
            logger.warning("ip-api.com returned an unusable body: %s", exc)
            raise UpstreamError(_UNEXPECTED_RESPONSE) from exc

    async def _send(self, ip: IPAddress) -> httpx.Response:
        try:
            return await self._client.get(f"/json/{ip}", params={"fields": _FIELDS})
        except httpx.TimeoutException as exc:
            logger.warning("ip-api.com timed out")
            raise UpstreamTimeoutError("The geolocation provider did not respond in time.") from exc
        except httpx.HTTPError as exc:
            logger.warning("ip-api.com request failed: %r", exc)
            raise UpstreamError("The geolocation provider could not be reached.") from exc

    def _raise_if_quota_exhausted(self) -> None:
        if self._clock() < self._quota_resets_at:
            raise UpstreamRateLimitedError(self._seconds_until_reset())

    def _track_quota(self, response: httpx.Response) -> None:
        remaining = response.headers.get("X-Rl")
        if remaining == "0" or response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            ttl = _parse_int(response.headers.get("X-Ttl"), _DEFAULT_RETRY_AFTER_SECONDS)
            self._quota_resets_at = self._clock() + ttl

    def _seconds_until_reset(self) -> int:
        return max(1, round(self._quota_resets_at - self._clock()))


def _parse_int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _failure_to_error(ip: IPAddress, message: str | None) -> GeolocationError:
    # The service rejects non-public addresses before calling the provider, so
    # these first two branches only fire if the two disagree about a range.
    if message in {"private range", "reserved range"}:
        return NonPublicIpAddressError(
            f"'{ip}' is not a public IP address and has no geographic location."
        )
    if message == "invalid query":
        return InvalidIpAddressError(f"'{ip}' is not a valid IPv4 or IPv6 address.")
    return GeolocationNotFoundError(f"No geolocation data is available for '{ip}'.")


def _to_geolocation(ip: IPAddress, data: _IpApiResponse) -> Geolocation:
    country = (
        Country(code=data.country_code, name=data.country)
        if data.country_code and data.country
        else None
    )
    region = Region(code=data.region, name=data.region_name) if data.region_name else None
    coordinates = (
        Coordinates(latitude=data.lat, longitude=data.lon)
        if data.lat is not None and data.lon is not None
        else None
    )
    return Geolocation(
        ip_address=str(ip),
        ip_version=ip.version,
        location=Location(
            country=country,
            region=region,
            city=data.city,
            postal_code=data.zip,
            coordinates=coordinates,
            timezone=data.timezone,
        ),
        network=Network(
            isp=data.isp,
            organization=data.org,
            autonomous_system=_parse_autonomous_system(data.autonomous_system),
        ),
    )


def _parse_autonomous_system(value: str | None) -> AutonomousSystem | None:
    """Parse ip-api.com's combined "AS15169 Google LLC" field."""
    match = _AS_PATTERN.match(value or "")
    if match is None:
        return None
    return AutonomousSystem(number=int(match["number"]), name=match["name"] or None)
