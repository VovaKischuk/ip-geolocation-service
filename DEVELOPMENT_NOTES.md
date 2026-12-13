# Development Notes

## Implementation walkthrough

I built this in four passes, contract first:

1. **Probe the upstream.** Before writing any code I called ip-api.com directly for a
   public IPv4 address, an IPv6 address, a private address and a malformed one, to see the
   real success and failure bodies and the rate-limit headers (`X-Rl`, `X-Ttl`). The
   provider's error mapping is based on those observed responses, not on assumptions.
2. **Write the OpenAPI spec.** I designed the URLs, response schema, error format and
   every status code in `openapi.yaml` before any Python. Writing examples for each
   error forced decisions early, such as whether a private IP is a 404 or a 422.
3. **Implement inside out.** Response models mirror the spec's components. Next came
   the domain errors, which own their status code and `code`. Then the ip-api.com
   provider, the service (provider-independent rules), and finally thin routes plus the
   app factory. I smoke-tested every endpoint against the real ip-api.com before writing tests.
4. **Tests, then hardening.** Unit tests for the provider and service, integration tests
   through the full HTTP stack, and contract tests tying the code to the spec. The tests
   found three real bugs (see *Challenges*), which I fixed before polishing ruff/mypy and docs.

Request flow:

```
GET /v1/geolocations/8.8.8.8
  → ProxyHeadersMiddleware   (resolves the real client IP for /me, trusted proxies only)
  → api/routes/              (FastAPI parses/validates the path into IPv4Address | IPv6Address)
  → domain/service.py        (normalizes IPv4-mapped IPv6, rejects non-public addresses)
  → providers/ip_api.py      (checks local quota, calls ip-api.com, maps the payload or error)
  → domain Geolocation       (or a domain error → RFC 9457 response in api/errors.py)
```

## Total time spent

**TODO: fill in your own estimate.** For reference, the build session itself
(spec, code, tests, docs) was the bulk of it; add the time you spend reviewing and
preparing for the walkthrough.

## Challenges and solutions

| Challenge | Solution |
|---|---|
| **The served spec was silently replaced.** Setting `app.openapi_schema` is the commonly documented way to serve a custom spec, but FastAPI 0.168 regenerates the schema whenever the route set changes, so `/docs` was showing a code-generated schema instead of the contract. | A contract test (`test_app_serves_the_spec_unchanged`) caught it. I fixed it with a small `FastAPI` subclass that overrides `openapi()`, which is explicit and doesn't depend on registration order. |
| **Multicast addresses passed the public check.** Python's `ipaddress.is_global` returns `True` for `224.0.0.1`. | A parametrized test over 15 special-purpose ranges caught it. The check is now `not ip.is_global or ip.is_multicast`. |
| **Bad upstream data produced a 500.** An out-of-range latitude from the provider failed Pydantic validation while the response model was being built, outside the `try` block, so it surfaced as an unhandled exception. | I moved the mapping into the guarded block, so any unusable upstream body becomes a `502 upstream_error`. A test now covers it. |
| **Clients could spoof their IP for `/me`.** Trusting `X-Forwarded-For` blindly lets any client choose the IP that gets looked up. | Uvicorn's `ProxyHeadersMiddleware` honors the header only when the direct peer is in `GEO_TRUSTED_PROXIES`. Both the trusted and untrusted cases are tested. |
| **ip-api.com bans clients that ignore its rate limit.** Its docs say an IP that keeps sending requests after a 429 gets blocked. | The provider records when the quota resets (from `X-Rl: 0` / `X-Ttl`) and fails fast with `503 + Retry-After` without contacting upstream until then. A fake clock makes this deterministic to test. |
| **Route ambiguity.** `/v1/geolocations/me` and `/v1/geolocations/{ip_address}` overlap. | `/me` is registered first, with a comment explaining why. `me` can never be a valid IP, so there's no real ambiguity. |
| **Validating `application/problem+json` against the spec.** openapi-core only deserializes `application/json` by default. | I registered an extra media-type deserializer in the test fixture. |
| **The core depended on FastAPI without anyone noticing.** The original flat `errors.py` held both the domain errors and the FastAPI exception handlers, so `service.py` and the ip-api.com adapter imported FastAPI indirectly. An import-graph check exposed it. | I split the code into `domain/`, `api/` and `providers/`, moved the HTTP mapping of errors into the API layer, moved the provider port into the domain, and added import-linter contracts so it can't regress. |
| **Local environment only had Python 3.9** (end of life since October 2025). | `uv` installs the interpreter the project pins (`.python-version`). The project targets **Python 3.14** (`requires-python = ">=3.14"`, ruff `py314`), and the Docker images use `python:3.14-slim`. All dependencies, including compiled ones (pydantic-core, uvloop, httptools), have 3.14 wheels. The code already used current idioms (`type` aliases, `X \| None`), so the upgrade needed no code changes. I first tried Python 3.15 (beta), but under 3.15.0b3 both mypy and pytest crashed with a segfault (exit code 139; the crash was in the PyYAML C extension), so I moved to the stable 3.14. |
| **Running the service with zero setup.** | A multi-stage `Dockerfile`. A `dev` stage runs the full check suite. The `runtime` stage copies only the production virtualenv into a clean slim image, runs as a non-root user, and has a `HEALTHCHECK`. `uv.lock` is copied before the source, so dependency layers are only rebuilt when the lockfile changes. `compose.yaml` wires up the `api` and an on-demand `tests` service. |

## GenAI usage

**TODO: review and rewrite this in your own words before submitting.** Draft below.

I built this with Claude Code as a pair programmer. I set the direction and the design
constraints, and it wrote most of the first drafts of code, tests and documentation.

- **What helped:** fast scaffolding. Reading the real upstream responses before writing
  the mapping. Generating broad parametrized tests, such as the list of special-purpose
  IP ranges, which is what caught the multicast bug. Keeping ruff/mypy strict without
  slowing down. Turning the error-mapping table into consistent spec examples.
- **What needed care:** AI-written code follows "common knowledge" that can be out of date.
  The textbook `app.openapi_schema = ...` override had stopped working in the installed
  FastAPI version, and only the contract test exposed it. That's the main reason I
  weighted the tests toward behavior and contract checks rather than implementation
  details. I also reviewed every status-code and naming decision myself, because those
  are the decisions I need to defend.

## API design decisions

**Spec-first, enforced by tests.** The brief makes the OpenAPI spec the source of truth,
so I wrote it by hand instead of generating it from code. Generated specs tend to have
weak descriptions and leak implementation details (titles like `Body_get_x`). The risk
of spec-first is drift between spec and code, so three test mechanisms prevent it:

1. Every integration-test response is validated against the spec (`openapi-core`).
2. The set of operations in the spec must exactly equal the set FastAPI would generate from the code.
3. `/openapi.json` must serve exactly the spec as written.

*Alternative considered:* generating the Pydantic models from the spec with
`datamodel-code-generator`. I rejected it for a codebase this size: the generated code is
noisy, and the response validation gives the same guarantee. On a larger API I'd reconsider.

**URL structure.** `GET /v1/geolocations/{ip_address}` models "the geolocation of an
address" as a read-only resource identified by the address. `GET /v1/geolocations/me`
follows the widely used `/users/me` alias convention.

*Alternatives considered:*
- `GET /v1/geolocation?ip=…`: a query string suggests search or filtering, but this is a lookup by identifier.
- A separate `/v1/my-ip` resource: it splits one concept across two resources.
- `POST /v1/geolocations:batch`: useful, but out of scope. Noted under *Production readiness*.

**Versioning.** I put the major version in the path (`/v1`). It's visible in logs, easy to
route at a gateway, and cache-friendly. Additive changes (new nullable fields) stay in v1.
Renames, removals or type changes ship as `/v2`. `/health` is deliberately unversioned,
because it's an operations contract rather than an API contract.

**Response shape.**
- Fields are grouped into `location` and `network`, and `country` and `region` each have
  `{code, name}`. Grouping keeps related data together, and a code (ISO 3166) is what
  clients should store or compare, while the name is for display.
- Every field is always present, with `null` for unknown values. A stable shape is easier
  to consume than optional keys, and the free data source genuinely leaves fields empty
  for some addresses.
- The `as` value (`"AS15169 Google LLC"`) is parsed into `{number, name}`, because clients
  filter on the ASN number.
- `ip_address` echoes the canonical form actually looked up. For example, `::ffff:8.8.8.8`
  comes back as `8.8.8.8` with `ip_version: 4`.
- Nothing provider-specific leaks out, so the provider can change without a v2.

**Error handling and status codes.**
- **Format:** RFC 9457 Problem Details. It's a standard rather than an invented format,
  and tools understand it. I added a stable `code` extension member for clients to
  branch on. `title` and `detail` are for people.
- **Every error path uses it**, including FastAPI's own 404/405 and unexpected exceptions.
  A 500 logs the stack trace but never returns it.
- **`422` for a malformed IP.** FastAPI uses 422 for request validation, and the request
  is syntactically fine HTTP with semantically invalid content. A `400` would also be
  defensible. What matters is that it's consistent and documented.
- **`422` for private or reserved IPs, not `404`.** The address is valid, but asking for
  its location is meaningless. That isn't a missing resource, and retrying will never
  help. These addresses are rejected locally, without spending upstream quota.
- **`404` only when the provider has no data** for a valid public address.
- **`503 + Retry-After` when the upstream quota runs out, not `429`.** A 429 would tell the
  client *it* sent too many requests, which may be false, since the quota is shared by
  every client of the service. 503 says the service is temporarily unavailable, and
  `Retry-After` says when to come back.
- **`502` for upstream errors and `504` for upstream timeouts**, the standard gateway
  semantics. They let a client or load balancer tell "you sent something wrong" (4xx)
  apart from "my dependency is down" (5xx).

**Validation at the edge.** The path parameter is typed `IPvAnyAddress`, so FastAPI parses
it and everything below the route works with real `IPv4Address` and `IPv6Address`
objects, never strings.

## Architecture: built for more data sources

The brief asks for one data source, and the service ships with exactly one. But
which source to use is the decision most likely to change (see the production
recommendation below), so I made adding a source cheap, without adding a second one.

**What's in place:**

- **A port** (`domain/ports.py`): the `GeolocationProvider` protocol, one method,
  `lookup(ip) -> Geolocation`. The service depends only on this. Structural typing
  (`Protocol`) means adapters don't inherit from anything, and test doubles are plain classes.
- **An adapter per source** (`providers/ip_api.py`). Each adapter keeps its vendor's
  field names, error messages and rate-limit headers to itself and translates them
  into the domain model and domain errors (an anti-corruption layer).
- **Per-provider settings** (`config.py`). `GEO_PROVIDER` selects the source, and each
  provider owns a nested block (`GEO_IP_API__TIMEOUT_SECONDS`), so new providers never
  collide on setting names. An unknown provider name fails validation at startup,
  not on the first request.
- **A factory** (`providers/factory.py`). It builds the selected provider *and the
  resources it owns*. A web API needs an HTTP client, a database needs an open file.
  It registers their cleanup on the lifespan's `AsyncExitStack`, so `main.py` doesn't
  care what a provider opens.
- **A compile-time completeness check.** The factory matches on the `ProviderName`
  literal and ends with `assert_never`. Adding a name to the config without a builder
  is a **mypy error**, not a runtime `KeyError`. I verified this by temporarily adding
  a second name: mypy pointed at the missing `case`.
- **A shared provider contract** (`tests/unit/providers/contract.py`). Behavior every
  provider must have: not found → 404 error, rate limit → error with `retry_after`,
  timeout, unreachable source, unusable data. A new provider's test module subclasses
  it and describes how to stage each scenario. All providers are then held to the
  same behavior, so swapping one can't silently change what clients see.

**Why a function with `match`, not a registry of classes or plugins.** A dict registry
(`{"ip_api": build_ip_api}`) would work too, but mypy can't prove it's complete.
Abstract factory classes and plugin discovery (entry points, importing by string)
add indirection that pays off with many third-party providers, not with a handful
chosen by the team. A `match` is the simplest thing that's type-checked and readable.

**Why the factory now and not earlier:** with one hard-coded provider, a constructor
call in `main.py` was enough and a factory would have been ceremony. Once the source
is *chosen by configuration*, creating the right object with its resources is real
logic, and it deserves its own place.

**What adding a provider touches:** a new adapter module, a settings model plus a
`ProviderName` entry, one `case` in the factory, and a test module that subclasses
the contract. Routes, the service, the response models, the error handling and the
OpenAPI contract stay unchanged. The step-by-step recipe is in the README.

## Architecture: layers and enforced boundaries

```
main  ──►  api ──────┐
  │                  ├──►  domain
  └──────► providers ┘
```

- **`domain/`** is the core: models, the provider port, domain errors and the service
  rules. It imports nothing from the other layers and no frameworks.
- **`api/`** is the HTTP adapter: routes, dependencies, and the translation of domain
  errors into RFC 9457 responses.
- **`providers/`** are the data-source adapters and the factory that builds them.
- **`main.py`** is the composition root, the only place that knows every layer.

I chose layer folders over FastAPI's official template (`core/`, `crud/`, a schema
file per resource) because, at this size, the template would produce folders with
one file each, while the layers say something real: which direction dependencies go.

**Domain errors vs HTTP errors.** Domain errors carry only a stable `code` and a
`detail`, plus data such as `retry_after_seconds`. Status codes, titles and the
`Retry-After` header live in a table in `api/errors.py`. A unit test checks that every
domain error has an entry, so a new error can't ship without a decided status code.
The trade-off: adding an error touches two files instead of one. In return, the core
has no HTTP knowledge, and another adapter (a CLI, a message consumer) could report
the same errors its own way.

**Enforced, not just documented.** Three [import-linter](https://import-linter.readthedocs.io)
contracts in `pyproject.toml` run in `make lint` and in the Docker test container:
the layer order, "domain imports no FastAPI/Starlette/httpx/uvicorn/config", and
"providers import no web framework". I checked that they catch real violations,
including transitive ones: `providers → api.dependencies → fastapi` is reported with
the full import chain.

## Data source selection: third-party API vs local database

**Choice: Option A, the ip-api.com API**, behind a `GeolocationProvider` protocol.

Why ip-api.com among the APIs:
- No API key, so a reviewer can run the project with zero setup.
- Good data quality, including ISP, organization, ASN and IPv6 support.
- It reports its quota in response headers (`X-Rl`, `X-Ttl`), which made correct,
  testable rate-limit handling possible. Most free alternatives just return 429.
- Drawbacks I accepted: 45 requests per minute, no HTTPS on the free tier, and
  non-commercial use only.

| | Third-party API | Local database (e.g. MaxMind GeoLite2) |
|---|---|---|
| Setup | None | Account, license key, download job |
| Latency | Network round trip (~50–200 ms) | Microseconds, in-process |
| Availability | Depends on a third party | No runtime dependency |
| Throughput | Capped by quota | Unlimited |
| Data freshness | Always current | Only as fresh as the last update (weekly for GeoLite2) |
| Privacy | Client IPs are sent to a third party | Data stays in-house |
| Cost | Free tier limited; paid per request | Free (GeoLite2) or flat license (GeoIP2) |

**For a take-home** the API was the right choice: it needs no setup, and it exercises
the more interesting failure handling the brief asks for (timeouts, rate limits,
unreliable responses).

**For production I'd recommend a local database**, for example MaxMind GeoIP2 or
GeoLite2, refreshed by a scheduled job that downloads the new file, validates it and
swaps it in atomically. In a digital health context the privacy point is decisive:
an IP address is personal data under GDPR and one of HIPAA's 18 identifiers, and sending
every user's IP to a free third-party service over plain HTTP is hard to justify.
It also removes the quota ceiling and the runtime dependency. Because of the provider
protocol and the factory, that switch means one `MaxMindProvider` adapter plus its settings and a `case` in the factory. The API contract,
routes, service and most tests stay the same.

## Production readiness: what I'd do next

1. **Switch the data source to a local MaxMind database** (see above), or at minimum
   ip-api.com Pro over HTTPS. Plain-HTTP transmission of client IPs is the most serious
   gap today.
2. **Caching.** IP geolocation changes slowly. A Redis cache with a TTL of about 24 hours
   in front of the provider would absorb most traffic and multiply the effective quota.
   I'd also add `Cache-Control` headers (`public` for `/{ip_address}`, `private` for `/me`).
3. **Shared rate-limit state.** Quota tracking is in-process, so N workers or pods each
   believe they have the full quota. I'd move it to Redis, or let the cache make it moot.
4. **Protect the service itself:** API-key or OAuth authentication and per-client rate
   limiting at the gateway, so one consumer can't exhaust the shared upstream quota for
   everyone.
5. **Observability:** structured JSON logs with request IDs; metrics for request
   rate/latency/errors by `code`, upstream latency and remaining quota; OpenTelemetry
   tracing across the upstream call; alerts on the 5xx rate and quota exhaustion.
6. **Resilience:** a single retry with jittered backoff on connection errors only (the
   lookup is idempotent), a circuit breaker so a dead provider fails fast, and optionally
   a fallback provider chain behind the same protocol.
7. **Readiness vs liveness:** keep `/health` as liveness and add `/ready`, which checks
   dependencies such as the cache or a loaded database file.
8. **Delivery pipeline:** CI that builds the Docker image and runs `docker compose run --rm tests`
   plus spec linting (Redocly/Spectral) and breaking-change detection on the spec
   (`oasdiff`) for every PR, and contract-test mocks published from the spec for consumers.
9. **Privacy and compliance:** a documented data-processing basis for IP lookups,
   redaction or hashing of IPs in logs, a retention policy, and a DPA with the provider
   if one remains.
10. **API additions driven by consumer need:** a batch lookup endpoint, and an optional
    `fields` filter to keep payloads small for mobile clients.
