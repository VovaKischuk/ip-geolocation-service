from ipaddress import IPv6Address

from geolocation_service.domain.errors import NonPublicIpAddressError
from geolocation_service.domain.models import Geolocation, IPAddress
from geolocation_service.domain.ports import GeolocationProvider


class GeolocationService:
    """Applies lookup rules that hold whichever provider supplies the data."""

    def __init__(self, provider: GeolocationProvider) -> None:
        self._provider = provider

    async def lookup(self, ip: IPAddress) -> Geolocation:
        # "::ffff:8.8.8.8" is an IPv4 address carried over IPv6; look up the IPv4 address.
        if isinstance(ip, IPv6Address) and (mapped := ip.ipv4_mapped) is not None:
            ip = mapped
        if not ip.is_global or ip.is_multicast:
            # Private, loopback, link-local, CGNAT, documentation, multicast and other
            # reserved ranges have no location. Rejecting them here saves upstream quota.
            # (`is_global` alone lets most multicast ranges through.)
            raise NonPublicIpAddressError(
                f"'{ip}' is not a public IP address and has no geographic location."
            )
        return await self._provider.lookup(ip)
