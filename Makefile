.PHONY: up down logs migrate test lint typecheck check fe-check synthetic

COMPOSE := docker compose
API := $(COMPOSE) exec -T api
TEST_DB := postgresql://rie:rie_local_dev@db:5432/rie_test

up:        ## Build and start the stack
	$(COMPOSE) up -d --build

down:      ## Stop the stack
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f api

migrate:   ## Apply migrations to the dev database
	$(API) alembic upgrade head

test:      ## Run backend tests against the test database (migrations round-trip first)
	$(API) sh -c "DATABASE_URL=$(TEST_DB) alembic upgrade head && DATABASE_URL=$(TEST_DB) alembic downgrade base && DATABASE_URL=$(TEST_DB) alembic upgrade head && DATABASE_URL=$(TEST_DB) pytest --cov=app"

synthetic: ## Regenerate synthetic household fixtures
	$(API) python -m app.synthetic --out tests/fixtures/synthetic/households.json

lint:
	$(API) ruff check . && $(API) ruff format --check .

typecheck:
	$(API) mypy

check: lint typecheck test fe-check  ## Everything CI runs

NODE := docker run --rm -v $(CURDIR)/frontend:/app -w /app -u $(shell id -u):$(shell id -g) -e npm_config_cache=/tmp/.npm node:22-alpine

fe-check:  ## Frontend lint, format, type check, tests, build (in a Node container)
	$(NODE) sh -c "npm ci --no-audit --no-fund && npm run lint && npm run format:check && npm run typecheck && npm test && npm run build"
