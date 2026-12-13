import ipaddress
from typing import Annotated

from fastapi import Depends, Request

from geolocation_service.domain.errors import NonPublicIpAddressError
from geolocation_service.domain.models import IPAddress
from geolocation_service.domain.service import GeolocationService


def get_geolocation_service(request: Request) -> GeolocationService:
    # Created once per process in the application lifespan (see main.py).
    service: GeolocationService = request.app.state.geolocation_service
    return service


def get_client_ip(request: Request) -> IPAddress:
    # ProxyHeadersMiddleware has already replaced the peer address with the
    # X-Forwarded-For client when the peer is a trusted proxy.
    client = request.client  # None when the server can't tell, e.g. over a Unix socket
    try:
        return ipaddress.ip_address(client.host if client else "")
    except ValueError:
        raise NonPublicIpAddressError(
            "Could not determine a public IP address for this request."
        ) from None


ServiceDep = Annotated[GeolocationService, Depends(get_geolocation_service)]
ClientIpDep = Annotated[IPAddress, Depends(get_client_ip)]
