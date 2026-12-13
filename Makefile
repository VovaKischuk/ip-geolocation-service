.PHONY: install run test coverage lint format typecheck check docker-up docker-down docker-test

install:  ## Create .venv and install the app with dev dependencies
	uv sync

run:  ## Start the service with auto-reload on http://localhost:8000
	# --no-proxy-headers: the app handles X-Forwarded-For itself (see GEO_TRUSTED_PROXIES).
	uv run uvicorn --factory geolocation_service.main:create_app --reload --no-proxy-headers

test:  ## Run the test suite with coverage
	uv run pytest

coverage:  ## Run tests with branch coverage and open the HTML report
	uv run pytest --cov-branch --cov-report=term-missing --cov-report=html
	uv run python -m webbrowser -t "file://$(CURDIR)/htmlcov/index.html"

lint:  ## Lint, check formatting, spelling and architecture layers
	uv run ruff check .
	uv run ruff format --check .
	uv run codespell
	uv run lint-imports

format:  ## Autofix lint issues and format code
	uv run ruff check --fix .
	uv run ruff format .

typecheck:  ## Static type checking
	uv run mypy

check: lint typecheck test  ## Everything CI would run

docker-up:  ## Build and start the service in Docker on http://localhost:8000
	docker compose up --build -d

docker-down:  ## Stop and remove the Docker containers
	docker compose down

docker-test:  ## Run lint, type checks and tests inside a container
	docker compose run --rm --build tests
