"""Public facade for the engine domain module."""

from __future__ import annotations

from typing import Any

from app.engine.runner import NodeProgressCallback, run_workflow_spec
from app.workflows.schema import WorkflowSpec


async def execute_workflow(
    spec: WorkflowSpec,
    inputs: dict[str, Any],
    on_node_update: NodeProgressCallback | None = None,
) -> dict[str, Any]:
    return await run_workflow_spec(spec=spec, inputs=inputs, on_node_update=on_node_update)
