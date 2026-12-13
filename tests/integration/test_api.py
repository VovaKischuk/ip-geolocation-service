"""End-to-end tests through the HTTP layer with ip-api.com mocked.

Every response is also validated against openapi.yaml by the `client` fixture.
"""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from tests.conftest import CLIENT_IP, GOOGLE_DNS_PAYLOAD


def assert_problem(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"/problems/{code.replace('_', '-')}"


class TestGetGeolocation:
    def test_returns_geolocation_for_public_ipv4(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").respond(json=GOOGLE_DNS_PAYLOAD)

        response = client.get("/v1/geolocations/8.8.8.8")

        assert response.status_code == 200
        body = response.json()
        assert body["ip_address"] == "8.8.8.8"
        assert body["location"]["country"] == {"code": "US", "name": "United States"}
        assert body["network"]["autonomous_system"] == {"number": 15169, "name": "Google LLC"}

    def test_returns_geolocation_for_public_ipv6(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/2001:4860:4860::8888").respond(json=GOOGLE_DNS_PAYLOAD)

        response = client.get("/v1/geolocations/2001:4860:4860::8888")

        assert response.status_code == 200
        assert response.json()["ip_version"] == 6

    @pytest.mark.parametrize("value", ["999.1.1.1", "8.8.8", "not-an-ip", "1.2.3.4.5", "::g"])
    def test_rejects_malformed_address(self, client: TestClient, value: str) -> None:
        response = client.get(f"/v1/geolocations/{value}")

        assert_problem(response, 422, "invalid_ip_address")
        assert value in response.json()["detail"]

    def test_rejects_private_address_without_calling_upstream(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        response = client.get("/v1/geolocations/192.168.1.1")

        assert_problem(response, 422, "non_public_ip_address")
        assert not ip_api.calls

    def test_returns_404_when_upstream_has_no_data(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").respond(json={"status": "fail", "message": "no data"})

        response = client.get("/v1/geolocations/8.8.8.8")

        assert_problem(response, 404, "geolocation_not_found")

    def test_returns_503_with_retry_after_when_upstream_rate_limits(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").respond(429, headers={"X-Rl": "0", "X-Ttl": "42"})

        response = client.get("/v1/geolocations/8.8.8.8")

        assert_problem(response, 503, "upstream_rate_limited")
        assert response.headers["retry-after"] == "42"

    def test_returns_502_when_upstream_fails(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").respond(500)

        response = client.get("/v1/geolocations/8.8.8.8")

        assert_problem(response, 502, "upstream_error")

    def test_returns_504_when_upstream_times_out(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").mock(side_effect=httpx.ConnectTimeout("timed out"))

        response = client.get("/v1/geolocations/8.8.8.8")

        assert_problem(response, 504, "upstream_timeout")


class TestGetClientGeolocation:
    def test_looks_up_the_peer_address(self, client: TestClient, ip_api: respx.MockRouter) -> None:
        ip_api.get(f"/json/{CLIENT_IP}").respond(json=GOOGLE_DNS_PAYLOAD)

        response = client.get("/v1/geolocations/me")

        assert response.status_code == 200
        assert response.json()["ip_address"] == CLIENT_IP

    def test_ignores_forwarded_for_header_from_untrusted_peer(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get(f"/json/{CLIENT_IP}").respond(json=GOOGLE_DNS_PAYLOAD)

        response = client.get("/v1/geolocations/me", headers={"X-Forwarded-For": "1.1.1.1"})

        assert response.json()["ip_address"] == CLIENT_IP

    def test_uses_forwarded_for_header_from_trusted_proxy(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/1.1.1.1").respond(json=GOOGLE_DNS_PAYLOAD)

        with TestClient(client.app, client=("10.1.2.3", 50000)) as behind_proxy:
            response = behind_proxy.get(
                "/v1/geolocations/me", headers={"X-Forwarded-For": "1.1.1.1"}
            )

        assert response.json()["ip_address"] == "1.1.1.1"

    def test_rejects_non_public_client_address(self, client: TestClient) -> None:
        with TestClient(client.app, client=("127.0.0.1", 50000)) as local:
            response = local.get("/v1/geolocations/me")

        assert_problem(response, 422, "non_public_ip_address")

    def test_rejects_request_without_an_ip_peer(self, client: TestClient) -> None:
        with TestClient(client.app, client=("unix-socket", 0)) as no_ip:
            response = no_ip.get("/v1/geolocations/me")

        assert_problem(response, 422, "non_public_ip_address")


class TestFrameworkErrors:
    def test_unknown_route_uses_problem_format(self, client: TestClient) -> None:
        response = client.get("/v1/unknown")

        assert_problem(response, 404, "not_found")

    def test_wrong_method_uses_problem_format(self, client: TestClient) -> None:
        response = client.post("/v1/geolocations/8.8.8.8")

        assert_problem(response, 405, "method_not_allowed")

    def test_unexpected_error_returns_500_without_leaking_details(
        self, client: TestClient, ip_api: respx.MockRouter
    ) -> None:
        ip_api.get("/json/8.8.8.8").mock(side_effect=RuntimeError("secret internals"))

        with TestClient(client.app, raise_server_exceptions=False, client=(CLIENT_IP, 1)) as c:
            response = c.get("/v1/geolocations/8.8.8.8")

        assert_problem(response, 500, "internal_error")
        assert "secret" not in response.text


def test_health_does_not_call_upstream(client: TestClient, ip_api: respx.MockRouter) -> None:
    response = client.get("/health")

    assert response.json() == {"status": "ok"}
    assert not ip_api.calls
