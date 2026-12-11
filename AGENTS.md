# Workflow Studio — Agent Guide

Personal AI Agent / Python / HTTP workflow builder using React Flow + FastAPI + Remote MCP.

## Architecture Map
- `backend/` (`uv`, Python 3.12): **Modular Monolith + Vertical Slices + Functional Core / Imperative Shell**
  - `src/app/workflows/`: WorkflowSpec (Pydantic v2 + DAG validation + YAML), layout, storage
  - `src/app/engine/core/`: **Pure Functional Core** (planner, template interpolation, safe condition AST) — NO I/O, NO `fastapi`, NO `httpx`
  - `src/app/engine/nodes/`: Vertical slices (`agent.py`, `python.py`, `http.py`, `condition.py`)
  - `src/app/runs/`: Async execution, Cloud Tasks dispatch (local asyncio fallback), internal worker
  - `src/app/assistant/`: AI workflow generator endpoint
  - `src/app/mcp/`: Remote MCP (`MCPServer`, Streamable HTTP, `stateless_http=True`) mounted at `/mcp`
- `sandbox/` (`uv`, Python 3.12): Isolated Python execution service (`subprocess -I`, timeout, zero IAM/secrets in Cloud Run)
- `frontend/` (`bun`, React 19, React Flow, TypeScript): **Bulletproof React**
  - `src/shared/api/gen/`: Auto-generated from FastAPI `openapi.json` via `@hey-api/openapi-ts` (**NEVER hand-edit**)
  - `src/features/*`: Self-contained features (`canvas`, `workflows`, `runs`, `assistant`) — no cross-feature imports

## Architectural Invariants
1. **Cross-module access (backend)**: Only import `public.py` or `schema.py` of sibling modules. Enforced by `import-linter`.
2. **Purity**: `app.engine.core` must stay 100% pure (zero I/O or framework imports).
3. **Contract-First**: Whenever backend Pydantic schemas or routes change, run `make gen-api` to regenerate `frontend/src/shared/api/gen/`.
4. **Never execute untrusted Python in `backend/`**: Always call `sandbox` service (`SANDBOX_URL/execute`).

## Verification Harness Commands
- Full check: `make check`
- Backend only: `cd backend && uv run ruff check && uv run pyright && uv run lint-imports && uv run pytest`
- Sandbox only: `cd sandbox && uv run ruff check && uv run pytest`
- Regenerate Frontend SDK: `make gen-api`
- Frontend check: `cd frontend && bun run lint && bun run typecheck` (or `npm run lint && npm run typecheck`)

See `docs/architecture.md` for Cloud Run / Cloud Tasks / Firestore deployment details.
See `docs/observability-standard.md` for OpenTelemetry (HTTP / GenAI / MCP / DB / Messaging / Monitoring) and structured logging standards.
