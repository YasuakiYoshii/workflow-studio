from __future__ import annotations

import json
from typing import Any, cast

from fastapi import APIRouter, Request, Response
from pydantic_ai.ui.vercel_ai import VercelAIAdapter

from app.assistant import repo
from app.assistant.agent import (
    AssistantDeps,
    build_fallback_spec,
    resolve_model,
    workflow_agent,
)
from app.assistant.schema import (
    GenerateWorkflowRequest,
    GenerateWorkflowResponse,
    SaveThreadRequest,
    ThreadRecord,
)
from app.shared.config import get_settings
from app.workflows import public as workflows_public

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/chat")
async def chat_stream(request: Request) -> Response:
    """Vercel AI Data Stream Protocol (SSE) endpoint backed by PydanticAI."""
    raw_body = await request.body()
    payload: dict[str, Any] = {}
    if raw_body:
        try:
            loaded: Any = json.loads(raw_body)
            if isinstance(loaded, dict):
                payload = cast(dict[str, Any], loaded)
        except json.JSONDecodeError:
            payload = {}

    raw_wf_id = payload.get("workflow_id")
    raw_node_id = payload.get("selected_node_id")
    raw_err = payload.get("last_run_error")
    deps = AssistantDeps(
        workflow_id=raw_wf_id if isinstance(raw_wf_id, str) else None,
        selected_node_id=raw_node_id if isinstance(raw_node_id, str) else None,
        last_run_error=raw_err if isinstance(raw_err, str) else None,
    )

    return await VercelAIAdapter.dispatch_request(
        request,
        agent=workflow_agent,
        deps=deps,
        model=resolve_model(deps),
        sdk_version=7,
    )


@router.get("/threads/{workflow_id}", response_model=ThreadRecord)
def get_thread(workflow_id: str) -> ThreadRecord:
    return repo.get_thread(workflow_id)


@router.put("/threads/{workflow_id}", response_model=ThreadRecord)
def save_thread(workflow_id: str, req: SaveThreadRequest) -> ThreadRecord:
    return repo.save_thread(workflow_id=workflow_id, messages=req.messages)


@router.delete("/threads/{workflow_id}")
def clear_thread(workflow_id: str) -> dict[str, bool]:
    return {"deleted": repo.clear_thread(workflow_id)}


@router.post("/generate", response_model=GenerateWorkflowResponse)
async def generate_workflow(req: GenerateWorkflowRequest) -> GenerateWorkflowResponse:
    """One-shot REST endpoint for non-chat programmatic generation."""
    settings = get_settings()
    deps = AssistantDeps(workflow_id=req.current_workflow_id)
    if settings.llm_backend != "mock":
        result = await workflow_agent.run(
            f"次の要望を満たすワークフローを提案してください:\n{req.prompt}",
            deps=deps,
            model=resolve_model(deps),
        )
        spec = build_fallback_spec(req.prompt)
        msg = result.output or "AI でワークフローを生成しました。"
    else:
        spec = build_fallback_spec(req.prompt)
        msg = "モックモードでテンプレート構成のワークフローを生成しました。"

    saved_id: str | None = None
    if req.auto_save:
        saved = workflows_public.save_workflow(spec=spec, workflow_id=req.current_workflow_id)
        saved_id = saved.id

    return GenerateWorkflowResponse(
        message=msg,
        spec=spec,
        yaml_text=spec.to_yaml(),
        saved_workflow_id=saved_id,
    )
