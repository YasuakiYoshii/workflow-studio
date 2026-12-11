from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from app.shared.telemetry import emit_audit_log
from app.workflows import public
from app.workflows.schema import (
    ImportYamlRequest,
    NodePosition,
    RenameWorkflowRequest,
    SaveWorkflowRequest,
    ValidateWorkflowResult,
    WorkflowRecord,
    WorkflowSpec,
    WorkflowSummary,
    WorkflowVersionRecord,
    WorkflowVersionSummary,
)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


@router.get("", response_model=list[WorkflowSummary])
def list_workflows() -> list[WorkflowSummary]:
    return public.list_workflows()


@router.get("/{workflow_id}", response_model=WorkflowRecord)
def get_workflow(workflow_id: str) -> WorkflowRecord:
    record = public.get_workflow(workflow_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return record


@router.get("/{workflow_id}/yaml", response_class=PlainTextResponse)
def export_workflow_yaml(workflow_id: str) -> PlainTextResponse:
    record = public.get_workflow(workflow_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return PlainTextResponse(record.spec.to_yaml(), media_type="text/yaml")


@router.post("/validate", response_model=ValidateWorkflowResult)
def validate_workflow(payload: dict[str, Any]) -> ValidateWorkflowResult:
    return public.validate_workflow_dict(payload)


@router.post("", response_model=WorkflowRecord)
def save_workflow(req: SaveWorkflowRequest) -> WorkflowRecord:
    return public.save_workflow(
        spec=req.spec,
        workflow_id=req.id,
        ui_layout=req.ui_layout,
        note=req.note,
    )


@router.patch("/{workflow_id}/rename", response_model=WorkflowRecord)
def rename_workflow(workflow_id: str, req: RenameWorkflowRequest) -> WorkflowRecord:
    updated = public.rename_workflow(
        workflow_id=workflow_id,
        name=req.name,
        description=req.description,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return updated


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionSummary])
def list_workflow_versions(workflow_id: str) -> list[WorkflowVersionSummary]:
    if public.get_workflow(workflow_id) is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return public.list_workflow_versions(workflow_id)


@router.get("/{workflow_id}/versions/{version}", response_model=WorkflowVersionRecord)
def get_workflow_version(workflow_id: str, version: int) -> WorkflowVersionRecord:
    snap = public.get_workflow_version(workflow_id, version)
    if snap is None:
        raise HTTPException(status_code=404, detail="Workflow version not found")
    return snap


@router.post("/{workflow_id}/rollback/{version}", response_model=WorkflowRecord)
def rollback_workflow(workflow_id: str, version: int) -> WorkflowRecord:
    restored = public.rollback_workflow(workflow_id, version)
    if restored is None:
        raise HTTPException(status_code=404, detail="Workflow version not found")
    emit_audit_log(
        "workflow.rollback",
        "success",
        **{
            "app.workflow.id": workflow_id,
            "target_version": version,
            "app.workflow.version": restored.version,
        },
    )
    return restored


@router.post("/import-yaml", response_model=WorkflowRecord)
def import_workflow_yaml(req: ImportYamlRequest) -> WorkflowRecord:
    try:
        spec = WorkflowSpec.from_yaml(req.yaml_text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid YAML workflow: {exc}") from exc
    return public.save_workflow(spec=spec, workflow_id=req.id)


@router.patch("/{workflow_id}/layout", response_model=WorkflowRecord)
def update_layout(
    workflow_id: str,
    ui_layout: dict[str, NodePosition],
) -> WorkflowRecord:
    updated = public.update_workflow_layout(workflow_id, ui_layout)
    if updated is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return updated


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str) -> dict[str, bool]:
    deleted = public.delete_workflow(workflow_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Workflow not found")
    emit_audit_log("workflow.deleted", "success", **{"app.workflow.id": workflow_id})
    return {"deleted": True}
