.PHONY: check check-backend check-sandbox check-frontend gen-api dev-backend dev-sandbox dev-frontend

check: check-backend check-sandbox check-frontend

check-backend:
	cd backend && uv run ruff check
	cd backend && uv run pyright
	cd backend && uv run lint-imports
	cd backend && uv run pytest

check-sandbox:
	cd sandbox && uv run ruff check
	cd sandbox && uv run pytest

gen-api:
	cd backend && uv run python -c "import json; from app.main import app; open('../frontend/openapi.json', 'w').write(json.dumps(app.openapi(), indent=2, ensure_ascii=False))"
	cd frontend && (command -v bun >/dev/null 2>&1 && bun run gen:api || npm run gen:api)

check-frontend:
	cd frontend && (command -v bun >/dev/null 2>&1 && bun run lint && bun run typecheck || npm run lint && npm run typecheck)

dev-sandbox:
	cd sandbox && uv run uvicorn main:app --reload --port 8081

dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8080

dev-frontend:
	cd frontend && (command -v bun >/dev/null 2>&1 && bun run dev || npm run dev)
