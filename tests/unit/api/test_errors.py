import json

from geolocation_service.api.errors import PROBLEMS, geolocation_error_response
from geolocation_service.domain.errors import (
    GeolocationError,
    UpstreamRateLimitedError,
    UpstreamTimeoutError,
)


def all_subclasses(cls: type[GeolocationError]) -> set[type[GeolocationError]]:
    direct = set(cls.__subclasses__())
    return direct.union(*(all_subclasses(sub) for sub in direct))


def test_every_domain_error_has_an_http_mapping() -> None:
    # Adding a domain error without deciding its status code must fail the build.
    assert all_subclasses(GeolocationError) == set(PROBLEMS)


def test_error_codes_are_unique() -> None:
    codes = [error_class.code for error_class in PROBLEMS]
    assert len(codes) == len(set(codes))


def test_response_uses_mapped_status_and_title() -> None:
    response = geolocation_error_response(UpstreamTimeoutError("too slow"))

    assert response.status_code == 504
    assert json.loads(bytes(response.body)) == {
        "type": "/problems/upstream-timeout",
        "title": "Upstream provider timeout",
        "status": 504,
        "detail": "too slow",
        "code": "upstream_timeout",
    }
    assert "retry-after" not in response.headers


def test_rate_limit_response_carries_retry_after_header() -> None:
    response = geolocation_error_response(UpstreamRateLimitedError(retry_after_seconds=42))

    assert response.status_code == 503
    assert response.headers["retry-after"] == "42"
