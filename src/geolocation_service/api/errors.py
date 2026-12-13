"""Translation of errors into RFC 9457 Problem Details responses.

Domain errors know only *what* went wrong. This module decides how each one is
reported over HTTP: status code, title and headers. Every domain error must have
an entry in `PROBLEMS`; a unit test enforces that.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from geolocation_service.domain.errors import (
    GeolocationError,
    GeolocationNotFoundError,
    InvalidIpAddressError,
    NonPublicIpAddressError,
    UpstreamError,
    UpstreamRateLimitedError,
    UpstreamTimeoutError,
)

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"


@dataclass(frozen=True)
class ProblemType:
    status: HTTPStatus
    title: str


PROBLEMS: Mapping[type[GeolocationError], ProblemType] = {
    InvalidIpAddressError: ProblemType(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid IP address"),
    NonPublicIpAddressError: ProblemType(
        HTTPStatus.UNPROCESSABLE_ENTITY, "IP address is not public"
    ),
    GeolocationNotFoundError: ProblemType(HTTPStatus.NOT_FOUND, "Geolocation not found"),
    UpstreamError: ProblemType(HTTPStatus.BAD_GATEWAY, "Upstream provider error"),
    UpstreamTimeoutError: ProblemType(HTTPStatus.GATEWAY_TIMEOUT, "Upstream provider timeout"),
    UpstreamRateLimitedError: ProblemType(
        HTTPStatus.SERVICE_UNAVAILABLE, "Upstream rate limit reached"
    ),
}


def problem_response(
    status: HTTPStatus,
    code: str,
    title: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = {
        "type": f"/problems/{code.replace('_', '-')}",
        "title": title,
        "status": status.value,
        "detail": detail,
        "code": code,
    }
    return JSONResponse(body, status_code=status, headers=headers, media_type=PROBLEM_MEDIA_TYPE)


def geolocation_error_response(error: GeolocationError) -> JSONResponse:
    problem = PROBLEMS[type(error)]
    headers = (
        {"Retry-After": str(error.retry_after_seconds)}
        if isinstance(error, UpstreamRateLimitedError)
        else None
    )
    return problem_response(problem.status, error.code, problem.title, error.detail, headers)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(GeolocationError)
    async def handle_geolocation_error(_: Request, exc: GeolocationError) -> JSONResponse:
        return geolocation_error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The only client input is the `ip_address` path parameter, so a request
        # validation failure always means the address could not be parsed.
        value = next((error.get("input") for error in exc.errors()), None)
        return geolocation_error_response(
            InvalidIpAddressError(f"'{value}' is not a valid IPv4 or IPv6 address.")
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Routing errors raised by the framework itself: unknown path or wrong method.
        status = HTTPStatus(exc.status_code)
        return problem_response(
            status, status.name.lower(), status.phrase, str(exc.detail), exc.headers
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error", exc_info=exc)
        return problem_response(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            "internal_error",
            "Internal server error",
            "An unexpected error occurred.",
        )
