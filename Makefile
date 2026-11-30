.PHONY: up down reset bootstrap test test-unit lint demo audit inspect

include .env
export

up:          ## start PostgreSQL
	docker compose up -d --wait

down:        ## stop PostgreSQL (keeps data)
	docker compose down

reset:       ## stop and delete all local data
	docker compose down -v

bootstrap:   ## schema, least-privilege roles, synthetic data
	uv run eil-bootstrap

test:        ## everything, including database and MCP end-to-end tests
	uv run pytest -v

test-unit:   ## no database needed
	EIL_TEST_ADMIN_DSN= uv run pytest -v

lint:
	uv run ruff check .
	uv run ruff format --check .

demo:        ## real MCP client -> stdio -> server -> PostgreSQL
	uv run eil-demo

audit:       ## last 20 audited tool calls
	docker compose exec -T db psql -U eil_admin -d eil -c \
	  "SELECT called_at, tool_name, status, row_count, duration_ms, left(error_message, 60) AS error \
	   FROM audit.tool_calls ORDER BY called_at DESC LIMIT 20"
