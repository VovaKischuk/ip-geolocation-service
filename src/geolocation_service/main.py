import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from functools import cache
from importlib.resources import files
from typing import Any

import yaml
from fastapi import FastAPI
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from geolocation_service.api.errors import register_exception_handlers
from geolocation_service.api.routes import api_router
from geolocation_service.config import Settings, get_settings
from geolocation_service.domain.service import GeolocationService
from geolocation_service.providers.factory import build_provider


@cache
def load_openapi_spec() -> dict[str, Any]:
    """Load the handwritten OpenAPI document, which is the API contract."""
    spec: dict[str, Any] = yaml.safe_load(
        files("geolocation_service").joinpath("openapi.yaml").read_text(encoding="utf-8")
    )
    return spec


class _SpecFirstFastAPI(FastAPI):
    """Serves the handwritten contract at /openapi.json (and in /docs and /redoc)
    instead of a schema generated from the code."""

    def openapi(self) -> dict[str, Any]:
        return load_openapi_spec()


def _build_lifespan(
    settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One provider per process, shared by all requests. Whatever it opens
        # (HTTP connection pools, database files) is closed when the stack exits.
        async with AsyncExitStack() as resources:
            provider = await build_provider(settings, resources)
            app.state.geolocation_service = GeolocationService(provider)
            yield

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    logging.basicConfig(level=resolved.log_level)

    spec = load_openapi_spec()
    app = _SpecFirstFastAPI(
        title=spec["info"]["title"],
        version=spec["info"]["version"],
        lifespan=_build_lifespan(resolved),
    )
    app.include_router(api_router)
    register_exception_handlers(app)

    # noinspection PyTypeChecker
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=resolved.trusted_proxies)
    return app
