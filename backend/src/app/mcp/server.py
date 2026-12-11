"""Remote MCP Server (Streamable HTTP) with OTel MCP semantic convention spans."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from opentelemetry.trace import SpanKind

from app.runs import public as runs_public
from app.shared.telemetry import emit_audit_log, get_tracer
from app.workflows import public as workflows_public
from app.workflows.schema import WorkflowSpec

mcp = MCPServer("workflow-studio")


def _mcp_tool_span(tool_name: str, extra_attrs: dict[str, Any] | None = None) -> Any:
    attrs: dict[str, Any] = {
        "mcp.method.name": "tools/call",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": tool_name,
        "rpc.system": "jsonrpc",
    }
    if extra_attrs:
        attrs.update(extra_attrs)
    return get_tracer("app.mcp").start_as_current_span(
        f"tools/call {tool_name}",
        kind=SpanKind.SERVER,
        attributes=attrs,
    )


@mcp.tool()
def list_workflows() -> list[dict[str, Any]]:
    """List all saved workflows with ID, name, description, and version."""
    with _mcp_tool_span("list_workflows"):
        return [w.model_dump(mode="json") for w in workflows_public.list_workflows()]


@mcp.tool()
def get_workflow(workflow_id: str, format: str = "yaml") -> dict[str, Any]:
    """Get a workflow definition by ID as YAML (default) or JSON."""
    with _mcp_tool_span("get_workflow", {"app.workflow.id": workflow_id}):
        record = workflows_public.get_workflow(workflow_id)
        if record is None:
            return {"error": f"Workflow not found: {workflow_id}"}
        if format == "yaml":
            return {
                "id": record.id,
                "version": record.version,
                "yaml": record.spec.to_yaml(),
            }
        return record.model_dump(mode="json")


@mcp.tool()
def validate_workflow(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate a WorkflowSpec dict (Pydantic schema + DAG cycle check)."""
    with _mcp_tool_span("validate_workflow"):
        return workflows_public.validate_workflow_dict(spec).model_dump(mode="json")


@mcp.tool()
def save_workflow(spec: dict[str, Any], workflow_id: str | None = None) -> dict[str, Any]:
    """Create or update a workflow after Pydantic and DAG validation."""
    with _mcp_tool_span("save_workflow", {"app.workflow.id": workflow_id or "new"}):
        validated = WorkflowSpec.model_validate(spec)
        saved = workflows_public.save_workflow(
            spec=validated,
            workflow_id=workflow_id,
            note="MCP経由で保存",
        )
        emit_audit_log(
            "mcp.workflow.saved",
            "success",
            **{"app.workflow.id": saved.id, "app.workflow.version": saved.version},
        )
        return {
            "id": saved.id,
            "version": saved.version,
            "name": saved.spec.name,
            "node_count": len(saved.spec.nodes),
        }


@mcp.tool()
async def run_workflow(
    workflow_id: str,
    inputs: dict[str, Any] | None = None,
    wait: bool = False,
) -> dict[str, Any]:
    """Trigger an async workflow execution (set wait=True to block until completion)."""
    with _mcp_tool_span("run_workflow", {"app.workflow.id": workflow_id}):
        record = await runs_public.create_run(
            workflow_id=workflow_id,
            inputs=inputs or {},
            wait=wait,
        )
        emit_audit_log(
            "mcp.workflow.run_triggered",
            "success",
            **{"app.workflow.id": workflow_id, "app.run.id": record.id},
        )
        return record.model_dump(mode="json")


@mcp.tool()
def get_run_result(run_id: str) -> dict[str, Any]:
    """Fetch execution status, per-node states, outputs, and errors for a run."""
    with _mcp_tool_span("get_run_result", {"app.run.id": run_id}):
        record = runs_public.get_run(run_id)
        if record is None:
            return {"error": f"Run not found: {run_id}"}
        return record.model_dump(mode="json")
