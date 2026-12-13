import contextlib
import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from openapi_core import Config, OpenAPI
from openapi_core.templating.paths.exceptions import OperationNotFound, PathNotFound
from openapi_core.testing import MockRequest, MockResponse
from pydantic import HttpUrl

from geolocation_service.config import IpApiSettings, Settings
from geolocation_service.main import create_app, load_openapi_spec

IP_API_URL = "http://ip-api.test"
CLIENT_IP = "8.8.8.8"

GOOGLE_DNS_PAYLOAD: dict[str, Any] = {
    "status": "success",
    "country": "United States",
    "countryCode": "US",
    "region": "VA",
    "regionName": "Virginia",
    "city": "Ashburn",
    "zip": "20149",
    "lat": 39.03,
    "lon": -77.5,
    "timezone": "America/New_York",
    "isp": "Google LLC",
    "org": "Google Public DNS",
    "as": "AS15169 Google LLC",
}


@pytest.fixture(name="anyio_backend")
def anyio_backend_fixture() -> str:
    return "asyncio"


@pytest.fixture(name="ip_api")
def ip_api_fixture() -> Iterator[respx.MockRouter]:
    """Intercepts every request to the (fake) ip-api.com base URL."""
    with respx.mock(base_url=IP_API_URL, assert_all_called=False) as router:
        yield router


@pytest.fixture(name="settings")
def settings_fixture() -> Settings:
    return Settings(
        ip_api=IpApiSettings(base_url=HttpUrl(IP_API_URL)),
        trusted_proxies=["10.0.0.0/8"],
        _env_file=None,
    )


@pytest.fixture(name="openapi")
def openapi_fixture() -> OpenAPI:
    config = Config(extra_media_type_deserializers={"application/problem+json": json.loads})
    return OpenAPI.from_dict(load_openapi_spec(), config=config)


@pytest.fixture(name="client")
def client_fixture(
    settings: Settings, ip_api: respx.MockRouter, openapi: OpenAPI
) -> Iterator[TestClient]:
    """An API client whose every response must conform to openapi.yaml."""

    def validate_against_spec(response: httpx.Response) -> None:
        response.read()
        request = MockRequest(
            host_url="http://testserver",
            method=response.request.method.lower(),
            path=response.request.url.path,
        )
        # Only API operations are in the spec; skip /docs, unknown routes and the like.
        with contextlib.suppress(PathNotFound, OperationNotFound):
            openapi.validate_response(
                request,
                MockResponse(
                    data=response.content,
                    status_code=response.status_code,
                    content_type=response.headers["content-type"],
                    headers=dict(response.headers),
                ),
            )

    app = create_app(settings)
    with TestClient(app, client=(CLIENT_IP, 50000)) as test_client:
        test_client.event_hooks = {"response": [validate_against_spec]}
        yield test_client
