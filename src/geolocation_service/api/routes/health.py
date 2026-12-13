from fastapi import APIRouter

from geolocation_service.api.schemas import Health

router = APIRouter()


@router.get("/health")
async def get_health() -> Health:
    return Health()
