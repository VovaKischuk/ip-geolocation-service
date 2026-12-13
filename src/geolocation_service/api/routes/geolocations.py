from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import IPvAnyAddress

from geolocation_service.api.dependencies import ClientIpDep, ServiceDep
from geolocation_service.domain.models import Geolocation

router = APIRouter(prefix="/v1/geolocations")


# Registered before /{ip_address} so that "me" is not parsed as an address.
@router.get("/me")
async def get_client_geolocation(service: ServiceDep, client_ip: ClientIpDep) -> Geolocation:
    return await service.lookup(client_ip)


@router.get("/{ip_address}")
async def get_geolocation(
    service: ServiceDep, ip_address: Annotated[IPvAnyAddress, Path()]
) -> Geolocation:
    return await service.lookup(ip_address)
