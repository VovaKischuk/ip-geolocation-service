from ipaddress import ip_address

import pytest

from geolocation_service.domain.errors import NonPublicIpAddressError
from geolocation_service.domain.models import Geolocation, IPAddress, Location, Network
from geolocation_service.domain.service import GeolocationService

pytestmark = pytest.mark.anyio


class RecordingProvider:
    def __init__(self) -> None:
        self.looked_up: list[IPAddress] = []

    async def lookup(self, ip: IPAddress) -> Geolocation:
        self.looked_up.append(ip)
        return Geolocation(
            ip_address=str(ip),
            ip_version=ip.version,
            location=Location(
                country=None,
                region=None,
                city=None,
                postal_code=None,
                coordinates=None,
                timezone=None,
            ),
            network=Network(isp=None, organization=None, autonomous_system=None),
        )


@pytest.fixture(name="provider")
def provider_fixture() -> RecordingProvider:
    return RecordingProvider()


@pytest.fixture(name="service")
def service_fixture(provider: RecordingProvider) -> GeolocationService:
    return GeolocationService(provider)


@pytest.mark.parametrize("address", ["8.8.8.8", "2001:4860:4860::8888"])
async def test_public_address_is_passed_to_provider(
    service: GeolocationService, provider: RecordingProvider, address: str
) -> None:
    await service.lookup(ip_address(address))

    assert provider.looked_up == [ip_address(address)]


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",  # private
        "172.16.5.4",  # private
        "192.168.1.1",  # private
        "127.0.0.1",  # loopback
        "169.254.0.1",  # link-local
        "100.64.0.1",  # carrier-grade NAT
        "192.0.2.1",  # documentation
        "224.0.0.1",  # multicast
        "0.0.0.0",  # unspecified  # noqa: S104
        "255.255.255.255",  # broadcast
        "::1",  # IPv6 loopback
        "fe80::1",  # IPv6 link-local
        "fd00::1",  # IPv6 unique local
        "2001:db8::1",  # IPv6 documentation
        "::ffff:10.0.0.1",  # IPv4-mapped private address
    ],
)
async def test_non_public_address_is_rejected_without_calling_provider(
    service: GeolocationService, provider: RecordingProvider, address: str
) -> None:
    with pytest.raises(NonPublicIpAddressError):
        await service.lookup(ip_address(address))

    assert provider.looked_up == []


async def test_ipv4_mapped_ipv6_address_is_looked_up_as_ipv4(
    service: GeolocationService, provider: RecordingProvider
) -> None:
    result = await service.lookup(ip_address("::ffff:8.8.8.8"))

    assert provider.looked_up == [ip_address("8.8.8.8")]
    assert result.ip_version == 4
