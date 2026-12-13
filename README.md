# IP Geolocation Service

A FastAPI microservice that returns the approximate location (country, region,
city, coordinates, time zone) and network owner (ISP, organization, autonomous
system) of an IPv4 or IPv6 address. Data comes from [ip-api.com](https://ip-api.com).

The API contract is the handwritten OpenAPI document
[`src/geolocation_service/openapi.yaml`](src/geolocation_service/openapi.yaml).
The service serves that file as-is, and the tests check every response against it.

## Quick start

### With Docker (nothing else to install)

```bash
docker compose up --build -d        # http://localhost:8000
docker compose run --rm tests       # lint, type-check and test in a container
docker compose down
```

Or use `make docker-up`, `make docker-test` and `make docker-down`.

| Compose service | Image stage | Purpose |
|---|---|---|
| `api` | `runtime` | Slim Python 3.14 image with only the production virtualenv, running as a non-root user, with a `HEALTHCHECK` on `/health` |
| `tests` | `dev` | Same base image plus dev dependencies and tests. Runs ruff, mypy and pytest. Only starts on demand (`test` profile) |

Settings come from `.env` if it exists (see [Configuration](#configuration)).

### Locally

Requirements: Python 3.14 and [uv](https://docs.astral.sh/uv/). uv downloads Python 3.14 automatically if you don't have it.

```bash
make install   # or: uv sync
make run       # http://localhost:8000
```

Without `make`:

```bash
uv run uvicorn --factory geolocation_service.main:create_app --reload --no-proxy-headers
```

## API documentation

Once the service is running:

| URL | What |
|---|---|
| http://localhost:8000/docs | Swagger UI (interactive, "Try it out") |
| http://localhost:8000/redoc | ReDoc (reference view) |
| http://localhost:8000/openapi.json | Raw OpenAPI 3.1 document |

## Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/v1/geolocations/{ip_address}` | Look up a public IPv4 or IPv6 address |
| `GET` | `/v1/geolocations/me` | Look up the caller's own IP address |
| `GET` | `/health` | Liveness check (does not call the upstream provider) |

```console
$ curl -s localhost:8000/v1/geolocations/8.8.8.8 | jq
{
  "ip_address": "8.8.8.8",
  "ip_version": 4,
  "location": {
    "country": { "code": "US", "name": "United States" },
    "region": { "code": "VA", "name": "Virginia" },
    "city": "Ashburn",
    "postal_code": "20149",
    "coordinates": { "latitude": 39.03, "longitude": -77.5 },
    "timezone": "America/New_York"
  },
  "network": {
    "isp": "Google LLC",
    "organization": "Google Public DNS",
    "autonomous_system": { "number": 15169, "name": "Google LLC" }
  }
}

$ curl -s localhost:8000/v1/geolocations/999.1.1.1 | jq
{
  "type": "/problems/invalid-ip-address",
  "title": "Invalid IP address",
  "status": 422,
  "detail": "'999.1.1.1' is not a valid IPv4 or IPv6 address.",
  "code": "invalid_ip_address"
}
```

**Trying `/me` locally:** from `localhost`, your address is `127.0.0.1`, which has
no location, so the endpoint correctly returns `422 non_public_ip_address`. To
simulate a request arriving through a reverse proxy (`127.0.0.1` is a trusted proxy by default,
and `compose.yaml` also trusts Docker's private network ranges):

```bash
curl -s -H 'X-Forwarded-For: 1.1.1.1' localhost:8000/v1/geolocations/me
```

## Errors

All errors are [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457)
(`application/problem+json`) with a stable `code` field for clients to branch on.

| Status | `code` | When |
|---|---|---|
| 422 | `invalid_ip_address` | The path value is not an IPv4/IPv6 address |
| 422 | `non_public_ip_address` | Private, loopback, reserved, multicast, … address (never sent upstream) |
| 404 | `geolocation_not_found` | Valid public address, but the provider has no data for it |
| 502 | `upstream_error` | Provider unreachable, returned 5xx, or returned an unreadable body |
| 503 | `upstream_rate_limited` | Provider quota used up. Includes a `Retry-After` header |
| 504 | `upstream_timeout` | Provider did not answer within the timeout |
| 404 / 405 | `not_found` / `method_not_allowed` | Unknown route or wrong HTTP method |
| 500 | `internal_error` | Bug. Details are logged, never returned |

## Configuration

Environment variables (or a `.env` file, see [`.env.example`](.env.example)):

| Variable | Default | Description |
|---|---|---|
| `GEO_PROVIDER` | `ip_api` | Which geolocation provider to use. An unknown name stops the service at startup |
| `GEO_IP_API__BASE_URL` | `http://ip-api.com` | ip-api.com base URL (the Pro tier uses `https://pro.ip-api.com`) |
| `GEO_IP_API__TIMEOUT_SECONDS` | `5` | Upstream timeout before returning `504` |
| `GEO_TRUSTED_PROXIES` | `127.0.0.1` | Comma-separated IPs/CIDRs allowed to set `X-Forwarded-For` |
| `GEO_LOG_LEVEL` | `INFO` | Python log level |

Each provider has its own settings block, addressed with a double underscore
(`GEO_<PROVIDER>__<SETTING>`), so providers never share or collide on settings.

## Development

```bash
make test        # pytest with coverage (no network access needed, upstream is mocked)
make coverage    # same, plus branch coverage, and opens the HTML report in a browser
make lint        # ruff check + ruff format --check + codespell + lint-imports (layers)
make typecheck   # mypy --strict
make format      # autofix lint issues and format
make check       # all of the above
```

### Tests

| Suite | Covers |
|---|---|
| `tests/unit/providers/contract.py` | Behavior every provider must have (not found, rate limit, timeout, unreachable, unusable data). Reused by each provider's tests |
| `tests/unit/providers/test_ip_api.py` | ip-api.com passes the contract, plus its specifics: payload mapping, failure messages, quota tracking (HTTP mocked with `respx`) |
| `tests/unit/providers/test_factory.py` | Every configurable provider name builds, settings are wired in, resources are closed on shutdown |
| `tests/unit/domain/test_service.py` | Public-address rules: every non-public range is rejected without calling the provider |
| `tests/unit/api/test_errors.py` | Every domain error has an HTTP mapping, codes are unique, `Retry-After` is set |
| `tests/unit/test_config.py` | Environment variable parsing |
| `tests/integration/test_api.py` | Full HTTP stack (routing, validation, error handlers, proxy headers) with only ip-api.com mocked |
| `tests/integration/test_openapi_contract.py` | The spec is valid, and its operations exactly match the routes the code implements |

Every response in the integration suite is also validated against `openapi.yaml`
by a response hook on the test client (`tests/conftest.py`), so a response that
drifts from the documented schema fails the build.

### Project layout

The code is split into layers. Dependencies point one way only, towards `domain`:

```
src/geolocation_service/
├── main.py                 # Composition root: builds the app and wires the layers together
├── config.py               # Settings from environment variables
├── openapi.yaml            # API contract: the source of truth
│
├── api/                    # HTTP layer (FastAPI)
│   ├── routes/
│   │   ├── geolocations.py #   /v1/geolocations/me and /v1/geolocations/{ip_address}
│   │   └── health.py       #   /health
│   ├── dependencies.py     #   Injects the service and resolves the client IP
│   ├── errors.py           #   Domain error → RFC 9457 response (status, title, headers)
│   └── schemas.py          #   HTTP-only models (Health)
│
├── domain/                 # Core: no FastAPI, no HTTP client, no configuration
│   ├── models.py           #   Geolocation and its parts
│   ├── ports.py            #   GeolocationProvider: what any data source must do
│   ├── errors.py           #   What can go wrong, with stable codes
│   └── service.py          #   Provider-independent rules (public-address check, IPv4-mapped IPv6)
│
└── providers/              # Adapters to external data sources
    ├── factory.py          #   Builds the configured provider and the resources it owns
    └── ip_api.py           #   ip-api.com: mapping, error translation, quota tracking
```

```
main  ──►  api ──────┐
  │                  ├──►  domain
  └──────► providers ┘
```

`api` and `providers` don't know about each other. The rules are enforced by
[import-linter](https://import-linter.readthedocs.io) contracts in `pyproject.toml`
(`make lint` runs them): for example, importing FastAPI anywhere in `domain/` fails the build.

## Design decisions

The short version (the full reasoning is in [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md)):

- **Spec first.** `openapi.yaml` is written by hand and reviewed like code. The
  app serves it verbatim instead of generating one, and tests enforce that the
  implementation conforms to it.
- **Resource-oriented URLs.** `/v1/geolocations/{ip_address}` treats the geolocation
  of an address as a read-only resource. `me` is a reserved alias for the caller's
  address, the same convention as `/users/me`.
- **Versioning in the path** (`/v1`): visible, cacheable and easy to route at a gateway.
- **Stable response shape.** Fields are grouped into `location` and `network`, and
  unknown values are `null` rather than missing, so clients don't need to check
  whether a key exists.
- **Standard error format** (RFC 9457) with a machine-readable `code`.
- **Upstream failures map to gateway status codes** (502/503/504), so clients and
  load balancers can tell "you sent something wrong" apart from "a dependency is down".
- **Pluggable data sources.** Providers implement one `Protocol`, are selected by
  `GEO_PROVIDER`, and are built by a factory. Adding one doesn't touch routes, the
  service, the response models or the API contract. See the next section.

## Adding a geolocation provider

The service ships with one provider (ip-api.com), but it's built so another source,
such as a MaxMind database or a different web API, plugs in without changing
the rest of the application. For a provider called `example`:

1. **Adapter.** Create `providers/example.py` with a class whose
   `async def lookup(self, ip: IPAddress) -> Geolocation` maps the source's data
   to `Geolocation`, and its failures to the errors in `domain/errors.py`
   (`GeolocationNotFoundError`, `UpstreamTimeoutError`, …). No base class is needed:
   matching the `GeolocationProvider` protocol in `domain/ports.py` is enough.
   (If the source can fail in a genuinely new way, add a domain error and its HTTP
   mapping in `api/errors.py`. A test fails until the mapping exists.)
2. **Settings.** In `config.py`, add an `ExampleSettings` model, an
   `example: ExampleSettings` field on `Settings`, and `"example"` to `ProviderName`.
   Secrets such as API keys go in `SecretStr` fields, so they never appear in logs.
3. **Factory.** In `providers/factory.py`, add `case "example":` with a builder that
   creates the provider's resources (HTTP client, database reader) on the exit stack.
   Until you do, **mypy fails** on the `assert_never` guard, so a provider can't be
   half-registered.
4. **Tests.** In `tests/unit/providers/test_example.py`, provide `provider` and
   `upstream` fixtures and subclass `GeolocationProviderContract`. The new provider
   inherits the shared behavior tests. Add tests for its own mapping details.

Then run it with `GEO_PROVIDER=example`. Clients see no difference: the API, error
codes and OpenAPI document stay the same.

The same protocol also allows *wrapping* providers, for example a cache or a
fallback chain, built as providers that hold other providers:
`CachedProvider(FallbackProvider(primary, secondary))`.
