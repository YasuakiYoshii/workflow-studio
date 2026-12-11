from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RunStatus = Literal["queued", "running", "succeeded", "failed"]
NodeStatus = Literal["pending", "running", "succeeded", "failed", "skipped"]


class NodeRunState(BaseModel):
    status: NodeStatus = "pending"
    output: Any = None
    error: str | None = None
    duration_ms: int | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunRecord(BaseModel):
    id: str
    workflow_id: str
    workflow_version: int
    status: RunStatus = "queued"
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] | None = None
    error: str | None = None
    node_states: dict[str, NodeRunState] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None


class CreateRunRequest(BaseModel):
    workflow_id: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    wait: bool = False
