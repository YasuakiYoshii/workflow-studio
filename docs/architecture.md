# Architecture & GCP Deployment Guide

## 1. Local Development (Zero-Cost)
1. Terminal 1 (Python Sandbox): `make dev-sandbox` (`http://127.0.0.1:8081`)
2. Terminal 2 (FastAPI + Remote MCP): `make dev-backend` (`http://127.0.0.1:8080`, MCP at `/mcp`)
3. Terminal 3 (React Flow UI): `make dev-frontend` (`http://localhost:5173`)

## 2. Remote MCP Connection
Connect any Streamable HTTP MCP client (Cursor, Claude Code, Antigravity, etc.) to:
- URL: `http://127.0.0.1:8080/mcp` (or `https://<cloud-run-url>/mcp`)
- Header (when `MCP_BEARER_TOKEN` is set): `Authorization: Bearer <token>`

Available tools:
- `list_workflows`
- `get_workflow`
- `validate_workflow`
- `save_workflow`
- `run_workflow`
- `get_run_result`

## 3. Google Cloud Production Target (~$0/month for personal use)
- **Cloud Run ① (`backend`)**: Tokyo (`asia-northeast1`), `min-instances=0`, max timeout 3600s, request-based billing (covered by Always Free Tier 1).
- **Cloud Run ② (`sandbox`)**: Tokyo (`asia-northeast1`), 1st gen (gVisor), zero-permission service account, no secrets, internal ingress + IAM invoker granted only to `backend`.
- **Cloud Tasks**: Async dispatch to `POST /internal/execute/{run_id}` with OIDC token (1M free ops/month).
- **Firestore**: `workflows` and `runs` collections (Always Free 1GiB + 50k reads / 20k writes daily).
- **Artifact Registry**: Configure cleanup policy to keep only latest 2–3 images to stay within the 0.5GB free tier.
