"""Interfaces the domain needs from the outside world, implemented in `providers/`."""

from typing import Protocol

from geolocation_service.domain.models import Geolocation, IPAddress


class GeolocationProvider(Protocol):
    """A source of geolocation data, such as a third-party API or a local database.

    Implementations translate their own failures into `GeolocationError` subclasses,
    so callers never see transport- or vendor-specific exceptions.
    """

    async def lookup(self, ip: IPAddress) -> Geolocation: ...
