"""Public facade for the workflows domain module."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.workflows import repo
from app.workflows.schema import (
    NodePosition,
    ValidateWorkflowResult,
    WorkflowRecord,
    WorkflowSpec,
    WorkflowSummary,
    WorkflowVersionRecord,
    WorkflowVersionSummary,
)


def list_workflows() -> list[WorkflowSummary]:
    return [
        WorkflowSummary(
            id=r.id,
            name=r.spec.name,
            description=r.spec.description,
            node_count=len(r.spec.nodes),
            version=r.version,
            updated_at=r.updated_at,
        )
        for r in repo.list_records()
    ]


def get_workflow(workflow_id: str) -> WorkflowRecord | None:
    return repo.get_record(workflow_id)


def validate_workflow_dict(raw: dict[str, Any]) -> ValidateWorkflowResult:
    try:
        spec = WorkflowSpec.model_validate(raw)
        return ValidateWorkflowResult(valid=True, errors=[], node_count=len(spec.nodes))
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        ]
        return ValidateWorkflowResult(valid=False, errors=errors)


def save_workflow(
    spec: WorkflowSpec,
    workflow_id: str | None = None,
    ui_layout: dict[str, NodePosition] | None = None,
    note: str = "",
) -> WorkflowRecord:
    return repo.save_record(spec=spec, workflow_id=workflow_id, ui_layout=ui_layout, note=note)


def rename_workflow(
    workflow_id: str,
    name: str,
    description: str | None = None,
) -> WorkflowRecord | None:
    return repo.rename_record(workflow_id=workflow_id, name=name, description=description)


def list_workflow_versions(workflow_id: str) -> list[WorkflowVersionSummary]:
    return [
        WorkflowVersionSummary(
            workflow_id=v.workflow_id,
            version=v.version,
            name=v.spec.name,
            node_count=len(v.spec.nodes),
            note=v.note,
            created_at=v.created_at,
        )
        for v in repo.list_versions(workflow_id)
    ]


def get_workflow_version(workflow_id: str, version: int) -> WorkflowVersionRecord | None:
    return repo.get_version(workflow_id=workflow_id, version=version)


def rollback_workflow(workflow_id: str, target_version: int) -> WorkflowRecord | None:
    return repo.rollback_record(workflow_id=workflow_id, target_version=target_version)


def update_workflow_layout(
    workflow_id: str,
    ui_layout: dict[str, NodePosition],
) -> WorkflowRecord | None:
    return repo.update_layout(workflow_id=workflow_id, ui_layout=ui_layout)


def delete_workflow(workflow_id: str) -> bool:
    return repo.delete_record(workflow_id)
