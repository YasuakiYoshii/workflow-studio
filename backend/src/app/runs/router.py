from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.runs import public
from app.runs.schema import CreateRunRequest, RunRecord

router = APIRouter(tags=["runs"])


@router.get("/api/runs", response_model=list[RunRecord])
def list_runs(workflow_id: str | None = None, limit: int = 30) -> list[RunRecord]:
    return public.list_runs(workflow_id=workflow_id, limit=limit)


@router.post("/api/runs", response_model=RunRecord, status_code=202)
async def create_run(req: CreateRunRequest) -> RunRecord:
    try:
        return await public.create_run(
            workflow_id=req.workflow_id,
            inputs=req.inputs,
            wait=req.wait,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/runs/{run_id}", response_model=RunRecord)
def get_run(run_id: str) -> RunRecord:
    record = public.get_run(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return record


@router.post("/internal/execute/{run_id}", response_model=RunRecord)
async def internal_execute_run(run_id: str) -> RunRecord:
    """Internal Cloud Tasks worker target."""
    try:
        return await public.execute_run_by_id(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
