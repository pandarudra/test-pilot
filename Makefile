# Backend port comes from backend/.env (PORT), read by app/config.py.

run_backend:
	cd backend && uv run alembic upgrade head && uv run main.py

run_frontend:
	cd frontend && npm run dev

migrate:
	cd backend && uv run alembic upgrade head

test:
	cd backend && uv run ruff check . && uv run pytest tests -q
	cd frontend && npx eslint . && npx tsc --noEmit

# Controlled site with known bugs, for trying TestPilot locally (needs ALLOW_PRIVATE_TARGETS=true).
fixture_site:
	cd backend && uv run python tests/fixture_server.py 8765
