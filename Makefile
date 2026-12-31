.PHONY: help load-test load-test-copies load-test-clean k8s-local k8s-check k8s-down tmsis-layout tmsis-counties up down logs migrate test lint typecheck check fe-check preflight land queue queue-list synthetic golden snap-words manual review-packet \
	build deploy-local smoke undeploy-local reset-local deploy-logs audit secrets-scan \
	report report-test words oracle e2e e2e-dev e2e-check e2e-scan demo demo-dev deploy-env

COMPOSE := docker compose
LOAD := docker compose -f docker-compose.load.yml
CASES ?= 30000
AUDITED ?= 15000
API := $(COMPOSE) exec -T api
TEST_DB := postgresql://rie_api:rie_api_local_dev@db:5432/rie_test  # gitleaks:allow (dev-only)
TEST_OWNER_DB := postgresql://rie:rie_local_dev@db:5432/rie_test  # gitleaks:allow (dev-only)
TEST_ENV := DATABASE_URL=$(TEST_DB) MIGRATION_DATABASE_URL=$(TEST_OWNER_DB)
NODE := docker run --rm -v $(CURDIR)/frontend:/app -w /app -u $(shell id -u):$(shell id -g) -e npm_config_cache=/tmp/.npm node:26-alpine

# Local production-like deployment (docker-compose.deploy.yml)
IMAGE_TAG ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo local)
DEPLOY_ENV := .env.deploy
DEPLOY_PORT ?= 8080
# The URL testers open. For LAN testing: DEPLOY_BIND=0.0.0.0 DEPLOY_PUBLIC_URL=http://<ip>:8080
DEPLOY_PUBLIC_URL ?= http://localhost:$(DEPLOY_PORT)
DEPLOY := IMAGE_TAG=$(IMAGE_TAG) DEPLOY_PUBLIC_URL=$(DEPLOY_PUBLIC_URL) $(COMPOSE) -f docker-compose.deploy.yml --env-file $(DEPLOY_ENV)
SMOKE = set -a && . ./$(DEPLOY_ENV) && set +a && scripts/smoke.sh http://127.0.0.1:$(DEPLOY_PORT) $(DEPLOY_PUBLIC_URL)

help:      ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | expand -t 18

# --- Development stack (hot reload) ---------------------------------------------------

up:        ## Dev stack: Postgres + API (reload) + Vite, http://localhost:5173
	$(COMPOSE) up -d --build
	@# node_modules lives in an anonymous volume; renew it so newly added packages appear.
	$(COMPOSE) up -d --no-deps --renew-anon-volumes frontend

down:      ## Stop the dev stack
	$(COMPOSE) down

logs:      ## Follow dev API logs
	$(COMPOSE) logs -f api

migrate:   ## Apply migrations to the dev database
	$(API) sh -c "alembic upgrade head && python -m app.db.roles && python -m app.facts sync && python -m app.params load"

synthetic: ## Regenerate synthetic household fixtures
	$(API) python -m app.synthetic --out tests/fixtures/synthetic/households.json

demo-dev:  ## Example SNAP decisions in DEMO MODE on the dev stack, with a link to each
	$(API) python -m app.demo http://localhost:$(or $(FRONTEND_PORT),5173)

# --- Quality gates (same as CI) --------------------------------------------------------

test:      ## Backend tests + migration round trip + >=95% coverage gate
	$(API) sh -c "export $(TEST_ENV) && alembic upgrade head && alembic downgrade base && alembic upgrade head && python -m app.db.roles && pytest -n auto --dist worksteal --cov=app"

golden:    ## Run the golden policy cases (api/golden/) and print each result
	$(API) python -m app.golden run

oracle:    ## Compare the golden cases with PolicyEngine-US in its own container (#26), report in build/
	$(COMPOSE) --profile oracle up -d --wait policyengine
	mkdir -p build
	$(COMPOSE) run --rm --no-deps -e POLICYENGINE_ORACLE=true api python -m app.oracle > build/policyengine-oracle.md
	@cat build/policyengine-oracle.md

snap-words: ## Regenerate the page-token lists of the SNAP and SSI-method pages the bilingual words tests check (#135, #254)
	$(COMPOSE) run --rm --no-deps -T api python -m app.rules.programs.snap.vocabulary \
		> frontend/src/determination/snapRuleTokens.json
	$(COMPOSE) run --rm --no-deps -T api python -m app.rules.programs.snap.vocabulary --sha \
		> api/app/rules/programs/snap/page_tokens.sha256
	$(COMPOSE) run --rm --no-deps -T api python -m app.rules.programs.ssi_vocabulary \
		> frontend/src/determination/ssiRuleTokens.json
	$(COMPOSE) run --rm --no-deps -T api python -m app.rules.programs.ssi_vocabulary --sha \
		> api/app/rules/programs/ssi_page_tokens.sha256

lint:      ## Backend lint + format check
	$(API) ruff check . && $(API) ruff format --check .

typecheck: ## Backend mypy (strict)
	$(API) mypy

fe-check:  ## Frontend lint, format, tsc, tests with >=95% coverage gate, build
	$(NODE) sh -c "npm ci --no-audit --no-fund && npm run lint && npm run format:check && npm run typecheck && npm run test:coverage && npm run build"

check: lint typecheck test report-test fe-check  ## Everything CI runs

preflight: ## Fast pre-push checks (single migration head, token digest, lint, mypy) + main-behind warning
	scripts/preflight.sh

land:      ## The merge agent only (docs/merging.md): wait for a PR's checks, squash-merge when green
	scripts/land.sh $(PR)

queue:     ## Ready for the merge agent: make queue PR=123 [STACKED_ON=120] (merges nothing)
	scripts/queue.sh add $(PR) $(STACKED_ON)

queue-list: ## The merge queue, oldest first, with each PR's state and what it waits for
	scripts/queue.sh list

audit:     ## Known-vulnerability audit of locked Python and npm dependencies
	docker run --rm -v $(CURDIR)/api:/src:ro -w /src python:3.13-slim sh -c "pip install -q --root-user-action=ignore pip-audit && pip-audit --strict --disable-pip --no-deps -r requirements.lock && pip-audit --strict --disable-pip --no-deps -r requirements-dev.lock"
	$(NODE) npm audit --audit-level=high

secrets-scan: ## Scan the full git history for secrets (gitleaks)
	scripts/secrets-scan.sh

# --- Local production-like deployment for human testing --------------------------------

build:     ## Build production images rie-api:<sha> and rie-web:<sha>
	docker build --target prod -t rie-api:$(IMAGE_TAG) -t rie-api:local api
	rm -rf build/manual && mkdir -p build/manual
	docker run --rm -u $(shell id -u):$(shell id -g) -e RELEASE_REF=$(IMAGE_TAG) -v $(CURDIR)/build/manual:/out rie-api:$(IMAGE_TAG) python -m app.manual build /out
	docker build --target prod --build-context manual=build/manual -t rie-web:$(IMAGE_TAG) -t rie-web:local frontend

manual:    ## Generate the policy manual into build/manual (open build/manual/index.html)
	rm -rf build/manual && mkdir -p build/manual
	$(COMPOSE) run --rm --no-deps -v $(CURDIR)/build/manual:/out api python -m app.manual build /out

report-test: ## Tests of scripts/report: progress reports and review material (>=95% coverage)
	$(COMPOSE) run --rm --no-deps -v $(CURDIR):/repo:ro -w /repo/scripts/report -e COVERAGE_FILE=/tmp/.coverage api \
		python -m pytest -q -p no:cacheprovider -c /dev/null --rootdir . \
		--cov=. --cov-branch --cov-report=term-missing --cov-fail-under=95

words:     ## All screen texts in English and Spanish side by side, for a reviewer (build/words.csv)
	mkdir -p build
	python3 scripts/report/words.py build/words.csv

review-packet: manual ## The SNAP review packet for #137: spreadsheets, samples and the manual (build/review-packet.zip)
	$(COMPOSE) run --rm --no-deps -v $(CURDIR):/repo -w /repo/scripts/report api python packet.py /repo/build/review-packet
	cp -r build/manual build/review-packet/manual
	cd build && rm -f review-packet.zip && python3 -m zipfile -c review-packet.zip review-packet
	@echo "build/review-packet.zip: start with README.txt"

REPORT_DIR ?= reports/$(shell date +%Y-%m-%d)
report:    ## Build executive, state, federal and technical progress reports into reports/<date>/
	@mkdir -p reports
	$(API) sh -c "mkdir -p .report && export $(TEST_ENV) && pytest -q --cov=app --cov-report=json:.report/coverage.json --junitxml=.report/junit.xml >/dev/null"
	$(NODE) sh -c "npx vitest run --coverage --coverage.reporter=json-summary --coverage.reportsDirectory=.report/coverage --reporter=json --outputFile=.report/vitest.json >/dev/null"
	@{ $(MAKE) -s audit >/dev/null 2>&1 && echo dependency_audit=pass || echo dependency_audit=fail; \
	   $(MAKE) -s secrets-scan >/dev/null 2>&1 && echo secret_scan=pass || echo secret_scan=fail; } > reports/.scans
	@if curl -fsS -o /dev/null http://127.0.0.1:$(DEPLOY_PORT)/healthz 2>/dev/null; then \
		( $(SMOKE) ) > reports/.smoke 2>&1 || true; \
	else rm -f reports/.smoke; echo "Local deployment not running: smoke checks omitted (make deploy-local to include)"; fi
	python3 scripts/report/report.py --out $(REPORT_DIR)
	@echo "Reports written to $(REPORT_DIR)"

# Every target that runs the deployment's compose file needs every variable it names, including
# ones added since .env.deploy was made (such as DEPLOY_TEST_OTP_SECRET): top it up first.
deploy-env:
	@scripts/ensure-deploy-env.sh $(DEPLOY_ENV)

deploy-local: build deploy-env  ## Build, migrate, start and smoke-test at http://localhost:8080
	DEPLOY_PORT=$(DEPLOY_PORT) $(DEPLOY) up -d --wait db
	$(DEPLOY) run --rm migrate
	DEPLOY_PORT=$(DEPLOY_PORT) $(DEPLOY) up -d --wait api keycloak web edge
	@# A realm imported before #288 keeps its old sign-in theme (import skips existing realms).
	@# Cosmetic, so a failure warns instead of stopping the deploy.
	$(DEPLOY) exec -T keycloak sh -c '/opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080/auth --realm master --user admin --password "$$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null && /opt/keycloak/bin/kcadm.sh update realms/ri-eligibility -s loginTheme=ri-eligibility' \
		|| echo "WARNING: could not set the sign-in theme (the bootstrap admin in $(DEPLOY_ENV) no longer signs in). The site works; set Realm settings > Themes > Login theme to ri-eligibility in the admin console, or make reset-local."
	$(SMOKE)
	@echo ""
	@echo "Deployed $(IMAGE_TAG): $(DEPLOY_PUBLIC_URL)  (API docs: /api/docs)"
	@echo "Sign in as worker1, supervisor1, auditor1, policy1, assister1-3, admin1, rep1 or applicant1;"
	@echo "the shared synthetic password is DEPLOY_TEST_USER_PASSWORD in $(DEPLOY_ENV), and the"
	@echo "second factor a code from: set -a; . ./$(DEPLOY_ENV); scripts/totp.py (--uri worker1 for an app)."
	@echo "Synthetic data only. Expose to your LAN with: make deploy-local DEPLOY_BIND=0.0.0.0"
	@echo "Example SNAP decisions to look at, in DEMO MODE: make demo"

demo:      deploy-env ## Example SNAP decisions in DEMO MODE on deploy-local, with a link to each
	$(DEPLOY) exec -T api python -m app.demo $(DEPLOY_PUBLIC_URL)

smoke:     deploy-env ## Smoke-test the running local deployment
	$(SMOKE)

k8s-local: build deploy-env ## The Kubernetes manifests on a throwaway local cluster, at http://localhost:8090
	scripts/k8s-local.sh up $(IMAGE_TAG)

k8s-check: ## Smoke checks there, and copies stopped, added and replaced while users go on working
	scripts/k8s-local.sh check

k8s-down:  ## Delete that cluster
	scripts/k8s-local.sh down

PLAYWRIGHT_IMAGE := mcr.microsoft.com/playwright/python:v1.55.0-noble
DEV_TEST_PASSWORD := synthetic-dev-only-password  # gitleaks:allow (dev-only)
DEV_TEST_OTP_SECRET := synthetic-dev-only-otp-secret  # gitleaks:allow (dev-only, as in docker-compose.yml)

tmsis-layout: ## Read the T-MSIS Eligible file's layout from CMS's Data Guide (api/app/tmsis/layout.json)
	docker run --rm -u "$(shell id -u):$(shell id -g)" -e HOME=/tmp -v $(CURDIR):/repo -w /repo $(PLAYWRIGHT_IMAGE) sh -c "pip install -q --user playwright==1.55.0 && python scripts/tmsis_layout.py api/app/tmsis/layout.json"

tmsis-counties: ## Read the county of each Rhode Island ZIP code from the Census Bureau (api/app/tmsis/zip_county.json)
	python3 scripts/tmsis_counties.py api/app/tmsis/zip_county.json

# The image has the browsers of one Playwright release: keep it the version e2e/package.json names.
E2E_IMAGE := mcr.microsoft.com/playwright:v1.66.1-noble
E2E_RUN = docker run --rm --network host --ipc=host -u "$(shell id -u):$(shell id -g)" -e HOME=/tmp -e npm_config_cache=/tmp/.npm -e E2E_WORKERS -e BASE -e TEST_USER_PASSWORD -e TEST_OTP_SECRET -v $(CURDIR):/repo -w /repo/e2e $(E2E_IMAGE)
E2E = $(E2E_RUN) sh -c "npm ci --no-audit --no-fund --silent && npx playwright test $(ARGS)"; result=$$?; python3 scripts/e2e_scan.py e2e/playwright-report || result=1; echo "Videos, traces and results: e2e/playwright-report/index.html"; exit $$result

e2e: deploy-env ## Browser tests against deploy-local, with a video of each; ARGS="--project=firefox -g SNAP"
	@set -a && . ./$(DEPLOY_ENV) && set +a && export TEST_USER_PASSWORD="$$DEPLOY_TEST_USER_PASSWORD" TEST_OTP_SECRET="$$DEPLOY_TEST_OTP_SECRET" BASE=$(DEPLOY_PUBLIC_URL) && $(E2E)

e2e-dev:   ## Same, against the dev stack (make up)
	@export TEST_USER_PASSWORD=$(DEV_TEST_PASSWORD) TEST_OTP_SECRET=$(DEV_TEST_OTP_SECRET) BASE=http://localhost:5173 && $(E2E)

e2e-scan: deploy-env ## Fails when the last recordings hold a test password or authenticator secret
	@set -a && . ./$(DEPLOY_ENV) && set +a && TEST_USER_PASSWORD="$$DEPLOY_TEST_USER_PASSWORD" TEST_OTP_SECRET="$$DEPLOY_TEST_OTP_SECRET" python3 scripts/e2e_scan.py e2e/playwright-report

e2e-check: ## Types and formatting of the browser tests (starts no browser)
	$(E2E_RUN) sh -c "npm ci --no-audit --no-fund --silent && npm run check"

deploy-logs: deploy-env ## Follow logs of the local deployment
	$(DEPLOY) logs -f api keycloak web edge

undeploy-local: deploy-env ## Stop the local deployment (keeps its database)
	$(DEPLOY) down

load-test: ## Fill a throwaway database with CASES synthetic households and measure every page (docs/architecture/load-test.md)
	mkdir -p .load
	$(LOAD) build -q api tool
	$(LOAD) up -d --wait db
	$(LOAD) run --rm --entrypoint sh tool -c "alembic upgrade head && python -m app.db.roles && python -m app.facts sync"
	$(LOAD) run --rm tool examples
	$(LOAD) run --rm tool empty
	$(LOAD) run --rm tool copy 0 $(CASES) --audited $(AUDITED)
	$(LOAD) up -d --wait --scale api=1 api
	$(LOAD) run --rm --use-aliases tool measure

load-test-copies: ## Then: the same work with 1, 2 and 4 copies of the API on that database
	for n in 1 2 4; do \
		API_PROCESSES=1 API_CPUS=1 API_MEMORY=2g DB_POOL_SIZE=4 DB_MAX_OVERFLOW=3 AUDIT_POOL_SIZE=2 \
			$(LOAD) up -d --wait --scale api=$$n api balancer && \
		$(LOAD) run --rm --use-aliases tool measure --crowds-only --copies $$n --url http://balancer:8080/api || exit 1; \
	done

load-test-clean: ## Remove the load test's containers and database
	$(LOAD) down -v

reset-local: deploy-env ## Stop the local deployment and DELETE its database volume
	$(DEPLOY) down -v
