"""Checks that the handwritten OpenAPI spec and the application agree."""

from typing import Any

from fastapi.openapi.utils import get_openapi
from fastapi.testclient import TestClient
from openapi_core import OpenAPI

from geolocation_service.main import load_openapi_spec


def test_spec_is_a_valid_openapi_document(openapi: OpenAPI) -> None:
    openapi.check_spec()


def test_every_spec_operation_is_implemented_and_vice_versa(client: TestClient) -> None:
    def operations(spec: dict[str, Any]) -> set[tuple[str, str]]:
        return {(method, path) for path, item in spec["paths"].items() for method in item}

    # What FastAPI would document if it generated the spec from the code.
    generated = get_openapi(title="", version="", routes=client.app.routes)  # type: ignore[attr-defined]

    assert operations(generated) == operations(load_openapi_spec())


def test_app_serves_the_spec_unchanged(client: TestClient) -> None:
    assert client.get("/openapi.json").json() == load_openapi_spec()
