.PHONY: up down reset bootstrap test test-unit test-live lint demo ask audit audit-run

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

test-live:   ## live Claude acceptance scenarios (costs money; needs ANTHROPIC_API_KEY)
	EIL_LIVE_TESTS=1 uv run pytest -m live -v -p no:cacheprovider

ask:         ## make ask Q="What was our total spending in 2025?"
	uv run eil-ask "$(Q)"

demo:        ## real MCP client -> stdio -> server -> PostgreSQL
	uv run eil-demo

audit:       ## last 20 audited tool calls
	docker compose exec -T db psql -U eil_admin -d eil -c \
	  "SELECT called_at, tool_name, status, row_count, duration_ms, left(error_message, 60) AS error \
	   FROM audit.tool_calls ORDER BY called_at DESC LIMIT 20"

audit-run:   ## make audit-run RUN_ID=run-...  (MCP audit rows for one agent run)
	docker compose exec -T db psql -U eil_admin -d eil -c \
	  "SELECT called_at, tool_name, status, client_call_id, row_count, left(result_sha256, 12) AS result_sha \
	   FROM audit.tool_calls WHERE run_id = '$(RUN_ID)' ORDER BY called_at"
