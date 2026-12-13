"""Domain errors: what went wrong, independent of how it is reported.

Each error has a stable, machine-readable `code`. How an error is presented over
HTTP (status code, title, headers) is decided by the API layer, in `api/errors.py`.
"""

from typing import ClassVar


class GeolocationError(Exception):
    code: ClassVar[str]

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidIpAddressError(GeolocationError):
    code = "invalid_ip_address"


class NonPublicIpAddressError(GeolocationError):
    code = "non_public_ip_address"


class GeolocationNotFoundError(GeolocationError):
    code = "geolocation_not_found"


class UpstreamError(GeolocationError):
    code = "upstream_error"


class UpstreamTimeoutError(GeolocationError):
    code = "upstream_timeout"


class UpstreamRateLimitedError(GeolocationError):
    code = "upstream_rate_limited"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(
            "The geolocation provider's rate limit was reached. "
            f"Retry in {retry_after_seconds} seconds."
        )
        self.retry_after_seconds = retry_after_seconds
