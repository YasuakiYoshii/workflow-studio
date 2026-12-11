from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from app.workflows.schema import WorkflowSpec


class ThreadRecord(BaseModel):
    id: str
    workflow_id: str
    messages: list[dict[str, Any]] = Field(default_factory=lambda: [])
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SaveThreadRequest(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=lambda: [])


class GenerateWorkflowRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    current_workflow_id: str | None = None
    auto_save: bool = False


class GenerateWorkflowResponse(BaseModel):
    message: str
    spec: WorkflowSpec
    yaml_text: str
    saved_workflow_id: str | None = None
