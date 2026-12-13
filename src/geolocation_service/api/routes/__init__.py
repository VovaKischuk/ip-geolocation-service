from fastapi import APIRouter

from geolocation_service.api.routes import geolocations, health

api_router = APIRouter()
api_router.include_router(geolocations.router)
api_router.include_router(health.router)
