# AutoAtlas shortcuts. Run `make` or `make help` to list them.

# Use the project's virtual environment when it exists, so there is no need
# to activate it first.
PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

# Local development database (started by `make db-up`). These are local-only
# credentials; override DATABASE_URL to point somewhere else.
DB_CONTAINER      := autoatlas-db
DATABASE_URL      ?= postgresql://postgres:postgres@localhost:5432/autoatlas
TEST_DATABASE_URL ?= postgresql://postgres:postgres@localhost:5432/autoatlas_test

.DEFAULT_GOAL := help
.PHONY: help install db-up db-down db-reset load psql pipeline test test-all

help:  ## List the available commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

install:  ## Create .venv and install the dependencies
	python3 -m venv .venv
	.venv/bin/python -m pip install -r requirements.txt

db-up:  ## Start a local PostgreSQL 16 in Docker (with an empty test database)
	@docker start $(DB_CONTAINER) 2>/dev/null || docker run --name $(DB_CONTAINER) \
		-e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=autoatlas \
		-p 5432:5432 -d postgres:16
	@until docker exec $(DB_CONTAINER) pg_isready -h localhost -U postgres >/dev/null 2>&1; do sleep 1; done
	@docker exec $(DB_CONTAINER) psql -U postgres -tAc \
		"SELECT 1 FROM pg_database WHERE datname = 'autoatlas_test'" | grep -q 1 \
		|| docker exec $(DB_CONTAINER) createdb -U postgres autoatlas_test
	@echo "PostgreSQL is ready at $(DATABASE_URL)"

db-down:  ## Stop the local database (the data is kept)
	docker stop $(DB_CONTAINER)

db-reset:  ## Delete the local database container and all its data
	docker rm -f $(DB_CONTAINER)

load:  ## Create or update the schema, then load the cleaned CSVs
	DATABASE_URL=$(DATABASE_URL) $(PYTHON) -m src.load_postgres --init

psql:  ## Open a SQL prompt on the local database
	psql "$(DATABASE_URL)"

pipeline:  ## Download and clean the source data again (calls the public APIs)
	$(PYTHON) -m src.pipeline

test:  ## Run the tests that need no database
	$(PYTHON) -m pytest tests/ -v

test-all:  ## Run every test, as CI does (uses the test database, which is wiped)
	DATABASE_URL=$(TEST_DATABASE_URL) bash tests/run_tests.sh
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) $(PYTHON) -m pytest tests/ -v
