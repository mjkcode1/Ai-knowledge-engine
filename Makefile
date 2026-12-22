.PHONY: dev dev-slack dev-web dev-all test lint clean

# Core services (postgres + config-service + learning-engine + agent-service)
dev:
	docker compose up --build postgres config-service learning-engine agent-service

# Core + Slack bot
dev-slack:
	docker compose --profile slack up --build

# Core + Web UI
dev-web:
	docker compose --profile web up --build

# Everything
dev-all:
	docker compose --profile slack --profile web --profile meetings up --build

# Run unit tests
test:
	cd config-service && uv run pytest -v
	cd learning-engine && uv run pytest -v

# Run E2E tests (requires services running + real API keys)
test-e2e:
	bash tests/e2e_test.sh

# Run E2E scenario tests
test-scenarios:
	bash tests/e2e_scenario_b.sh
	bash tests/e2e_scenario_c.sh

# Run linter
lint:
	cd config-service && uv run ruff check .
	cd learning-engine && uv run ruff check .
	cd slack-bot && uv run ruff check .
	cd agent-service && uv run ruff check .

# Format code
fmt:
	cd config-service && uv run ruff format .
	cd learning-engine && uv run ruff format .
	cd slack-bot && uv run ruff format .
	cd agent-service && uv run ruff format .

# Clean up
clean:
	docker compose down -v
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true

# Database shell
db:
	docker compose exec postgres psql -U postgres self_learning_agents

# Generate alembic migration
migration:
	cd config-service && uv run alembic revision --autogenerate -m "$(msg)"

# Run alembic migrations
migrate:
	cd config-service && uv run alembic upgrade head
