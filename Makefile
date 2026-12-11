.PHONY: help up down logs migrate test lint typecheck check fe-check synthetic \
	build deploy-local smoke undeploy-local reset-local deploy-logs audit secrets-scan

COMPOSE := docker compose
API := $(COMPOSE) exec -T api
TEST_DB := postgresql://rie:rie_local_dev@db:5432/rie_test
NODE := docker run --rm -v $(CURDIR)/frontend:/app -w /app -u $(shell id -u):$(shell id -g) -e npm_config_cache=/tmp/.npm node:22-alpine

# Local production-like deployment (docker-compose.deploy.yml)
IMAGE_TAG ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo local)
DEPLOY_ENV := .env.deploy
DEPLOY := IMAGE_TAG=$(IMAGE_TAG) $(COMPOSE) -f docker-compose.deploy.yml --env-file $(DEPLOY_ENV)
DEPLOY_PORT ?= 8080

help:      ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | expand -t 18

# --- Development stack (hot reload) ---------------------------------------------------

up:        ## Dev stack: Postgres + API (reload) + Vite, http://localhost:5173
	$(COMPOSE) up -d --build

down:      ## Stop the dev stack
	$(COMPOSE) down

logs:      ## Follow dev API logs
	$(COMPOSE) logs -f api

migrate:   ## Apply migrations to the dev database
	$(API) alembic upgrade head

synthetic: ## Regenerate synthetic household fixtures
	$(API) python -m app.synthetic --out tests/fixtures/synthetic/households.json

# --- Quality gates (same as CI) --------------------------------------------------------

test:      ## Backend tests + migration round trip + >=95% coverage gate
	$(API) sh -c "DATABASE_URL=$(TEST_DB) alembic upgrade head && DATABASE_URL=$(TEST_DB) alembic downgrade base && DATABASE_URL=$(TEST_DB) alembic upgrade head && DATABASE_URL=$(TEST_DB) pytest --cov=app"

lint:      ## Backend lint + format check
	$(API) ruff check . && $(API) ruff format --check .

typecheck: ## Backend mypy (strict)
	$(API) mypy

fe-check:  ## Frontend lint, format, tsc, tests with >=95% coverage gate, build
	$(NODE) sh -c "npm ci --no-audit --no-fund && npm run lint && npm run format:check && npm run typecheck && npm run test:coverage && npm run build"

check: lint typecheck test fe-check  ## Everything CI runs

audit:     ## Known-vulnerability audit of locked Python and npm dependencies
	docker run --rm -v $(CURDIR)/api:/src:ro -w /src python:3.13-slim sh -c "pip install -q --root-user-action=ignore pip-audit && pip-audit --strict --disable-pip --no-deps -r requirements.lock && pip-audit --strict --disable-pip --no-deps -r requirements-dev.lock"
	$(NODE) npm audit --audit-level=high

secrets-scan: ## Scan the full git history for secrets (gitleaks)
	docker run --rm -v $(CURDIR):/repo:ro ghcr.io/gitleaks/gitleaks:latest git /repo --redact --no-banner

# --- Local production-like deployment for human testing --------------------------------

$(DEPLOY_ENV):
	@umask 077 && printf 'DEPLOY_DB_PASSWORD=%s\nDEPLOY_SECRET_KEY=%s\n' \
		"$$(openssl rand -hex 24)" "$$(openssl rand -hex 32)" > $(DEPLOY_ENV)
	@echo "Generated $(DEPLOY_ENV) with random local secrets (git-ignored)."

build:     ## Build production images rie-api:<sha> and rie-web:<sha>
	docker build --target prod -t rie-api:$(IMAGE_TAG) -t rie-api:local api
	docker build --target prod -t rie-web:$(IMAGE_TAG) -t rie-web:local frontend

deploy-local: $(DEPLOY_ENV) build  ## Build, migrate, start and smoke-test at http://localhost:8080
	DEPLOY_PORT=$(DEPLOY_PORT) $(DEPLOY) up -d --wait db
	$(DEPLOY) run --rm migrate
	DEPLOY_PORT=$(DEPLOY_PORT) $(DEPLOY) up -d --wait api web
	scripts/smoke.sh http://127.0.0.1:$(DEPLOY_PORT)
	@echo ""
	@echo "Deployed $(IMAGE_TAG): http://localhost:$(DEPLOY_PORT)  (API docs: /api/docs)"
	@echo "Synthetic data only. Expose to your LAN with: make deploy-local DEPLOY_BIND=0.0.0.0"

smoke:     ## Smoke-test the running local deployment
	scripts/smoke.sh http://127.0.0.1:$(DEPLOY_PORT)

deploy-logs: ## Follow logs of the local deployment
	$(DEPLOY) logs -f api web

undeploy-local: ## Stop the local deployment (keeps its database)
	$(DEPLOY) down

reset-local: ## Stop the local deployment and DELETE its database volume
	$(DEPLOY) down -v
