from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class WorkflowInputDef(BaseModel):
    type: Literal["string", "number", "boolean", "object", "array"] = "string"
    required: bool = True
    default: Any = None
    description: str = ""


class BaseNode(BaseModel):
    id: str = Field(..., pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,49}$")
    label: str = ""


class AgentNode(BaseNode):
    type: Literal["agent"] = "agent"
    model: str = "claude-sonnet-5-5"
    system_prompt: str = ""
    user_prompt: str
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    tools: list[str] = Field(default_factory=list)
    max_steps: int = Field(default=5, ge=1, le=20)


class PythonNode(BaseNode):
    type: Literal["python"] = "python"
    inputs: dict[str, Any] = Field(default_factory=dict)
    code: str = Field(..., min_length=1, description="Assign output to `result` variable")
    timeout_sec: int = Field(default=30, ge=1, le=120)


class HttpNode(BaseNode):
    type: Literal["http"] = "http"
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    timeout_sec: int = Field(default=30, ge=1, le=120)


class ConditionNode(BaseNode):
    type: Literal["condition"] = "condition"
    expression: str = Field(..., min_length=1, description="Safe boolean expression")


WorkflowNode = Annotated[
    AgentNode | PythonNode | HttpNode | ConditionNode,
    Field(discriminator="type"),
]


class WorkflowEdge(BaseModel):
    source: str
    target: str
    condition: str | None = None


class WorkflowSpec(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    inputs: dict[str, WorkflowInputDef] = Field(default_factory=dict)
    nodes: list[WorkflowNode] = Field(..., min_length=1)
    edges: list[WorkflowEdge] = Field(default_factory=lambda: [])
    outputs: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_dag(self) -> WorkflowSpec:
        node_ids = [n.id for n in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Duplicate node IDs detected")

        id_set = set(node_ids)
        adj: dict[str, list[str]] = {nid: [] for nid in id_set}
        for edge in self.edges:
            if edge.source not in id_set:
                raise ValueError(f"Unknown edge source node: {edge.source}")
            if edge.target not in id_set:
                raise ValueError(f"Unknown edge target node: {edge.target}")
            if edge.source == edge.target:
                raise ValueError(f"Self-loop is not allowed: {edge.source}")
            adj[edge.source].append(edge.target)

        state: dict[str, int] = {}

        def has_cycle(u: str) -> bool:
            state[u] = 1
            for v in adj[u]:
                if state.get(v, 0) == 1:
                    return True
                if state.get(v, 0) == 0 and has_cycle(v):
                    return True
            state[u] = 2
            return False

        for nid in id_set:
            if state.get(nid, 0) == 0 and has_cycle(nid):
                raise ValueError("Workflow graph contains a cycle")

        return self

    def to_yaml(self) -> str:
        return yaml.safe_dump(
            self.model_dump(mode="json", exclude_none=True),
            allow_unicode=True,
            sort_keys=False,
        )

    @classmethod
    def from_yaml(cls, yaml_text: str) -> WorkflowSpec:
        loaded = yaml.safe_load(yaml_text)
        if not isinstance(loaded, dict):
            raise ValueError("YAML root must be a mapping")
        return cls.model_validate(loaded)


class NodePosition(BaseModel):
    x: float
    y: float


class WorkflowRecord(BaseModel):
    id: str
    spec: WorkflowSpec
    ui_layout: dict[str, NodePosition] = Field(default_factory=dict)
    version: int = 1
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowSummary(BaseModel):
    id: str
    name: str
    description: str
    node_count: int
    version: int
    updated_at: datetime


class SaveWorkflowRequest(BaseModel):
    id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    spec: WorkflowSpec
    ui_layout: dict[str, NodePosition] | None = None
    note: str = ""


class RenameWorkflowRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = None


class WorkflowVersionRecord(BaseModel):
    workflow_id: str
    version: int
    spec: WorkflowSpec
    note: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowVersionSummary(BaseModel):
    workflow_id: str
    version: int
    name: str
    node_count: int
    note: str
    created_at: datetime


class ImportYamlRequest(BaseModel):
    id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    yaml_text: str


class ValidateWorkflowResult(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    node_count: int = 0
