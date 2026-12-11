"""Imperative Shell: orchestrates parallel layer execution with progress callbacks."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any, cast

from opentelemetry.trace import Status, StatusCode

from app.engine.core.planner import build_execution_layers
from app.engine.core.template import render_value
from app.engine.nodes.agent import execute_agent_node
from app.engine.nodes.condition import execute_condition_node
from app.engine.nodes.http import execute_http_node
from app.engine.nodes.python import execute_python_node
from app.shared.telemetry import get_logger, get_tracer, record_node_metric
from app.workflows.schema import (
    AgentNode,
    HttpNode,
    PythonNode,
    WorkflowEdge,
    WorkflowNode,
    WorkflowSpec,
)

NodeProgressCallback = Callable[[str, str, Any, str | None, int | None], Awaitable[None]]


async def _run_single_node(node: WorkflowNode, context: dict[str, Any]) -> Any:
    if isinstance(node, HttpNode):
        return await execute_http_node(node, context)
    if isinstance(node, PythonNode):
        return await execute_python_node(node, context)
    if isinstance(node, AgentNode):
        return await execute_agent_node(node, context)
    return await execute_condition_node(node, context)


def _should_skip_node(
    node_id: str,
    incoming_edges: list[WorkflowEdge],
    node_outputs: dict[str, Any],
    skipped_nodes: set[str],
) -> bool:
    if not incoming_edges:
        return False

    any_active_edge = False
    for edge in incoming_edges:
        if edge.source in skipped_nodes:
            continue
        if edge.condition is None:
            any_active_edge = True
            break
        source_out = node_outputs.get(edge.source)
        if isinstance(source_out, dict):
            branch_val = cast(dict[str, Any], source_out).get("branch")
            if str(branch_val) == edge.condition:
                any_active_edge = True
                break

    return not any_active_edge


async def run_workflow_spec(
    spec: WorkflowSpec,
    inputs: dict[str, Any],
    on_node_update: NodeProgressCallback | None = None,
) -> dict[str, Any]:
    """Execute a WorkflowSpec in parallel topological batches with OTel GenAI spans."""
    tracer = get_tracer("app.engine")
    log = get_logger("app.engine")
    layers = build_execution_layers(spec)
    node_map: dict[str, WorkflowNode] = {n.id: n for n in spec.nodes}
    incoming: dict[str, list[WorkflowEdge]] = {n.id: [] for n in spec.nodes}
    for edge in spec.edges:
        incoming[edge.target].append(edge)

    resolved_inputs: dict[str, Any] = {}
    for key, input_def in spec.inputs.items():
        if key in inputs:
            resolved_inputs[key] = inputs[key]
        elif input_def.default is not None:
            resolved_inputs[key] = input_def.default
        elif input_def.required:
            raise ValueError(f"Missing required workflow input: {key}")
    for key, val in inputs.items():
        resolved_inputs.setdefault(key, val)

    secrets = {
        k.removeprefix("WF_SECRET_"): v
        for k, v in os.environ.items()
        if k.startswith("WF_SECRET_")
    }
    node_outputs: dict[str, Any] = {}
    skipped_nodes: set[str] = set()

    with tracer.start_as_current_span(
        f"invoke_workflow {spec.name}",
        attributes={
            "gen_ai.operation.name": "invoke_workflow",
            "app.workflow.node_count": len(spec.nodes),
        },
    ) as wf_span:
        for layer in layers:

            async def _exec(nid: str) -> None:
                if _should_skip_node(nid, incoming[nid], node_outputs, skipped_nodes):
                    skipped_nodes.add(nid)
                    record_node_metric(node_map[nid].type, "skipped", 0.0)
                    if on_node_update:
                        await on_node_update(nid, "skipped", None, None, 0)
                    return

                node = node_map[nid]
                if on_node_update:
                    await on_node_update(nid, "running", None, None, None)

                op_name = (
                    "invoke_agent"
                    if node.type == "agent"
                    else "execute_tool"
                    if node.type == "python"
                    else f"node.{node.type}"
                )
                started = time.perf_counter()
                context: dict[str, Any] = {
                    "inputs": resolved_inputs,
                    "nodes": {k: {"output": v} for k, v in node_outputs.items()},
                    "secrets": secrets,
                }
                with tracer.start_as_current_span(
                    f"{op_name} {node.id}",
                    attributes={
                        "gen_ai.operation.name": op_name,
                        "app.node.id": node.id,
                        "app.node.type": node.type,
                    },
                ) as node_span:
                    try:
                        out = await _run_single_node(node, context)
                    except Exception as exc:
                        duration_sec = time.perf_counter() - started
                        duration_ms = int(duration_sec * 1000)
                        node_span.record_exception(exc)
                        node_span.set_status(Status(StatusCode.ERROR, str(exc)))
                        node_span.set_attribute("error.type", type(exc).__name__)
                        record_node_metric(node.type, "failed", duration_sec)
                        log.error(
                            "workflow.node.failed",
                            **{
                                "app.node.id": node.id,
                                "app.node.type": node.type,
                                "error.type": type(exc).__name__,
                                "duration_ms": duration_ms,
                            },
                        )
                        if on_node_update:
                            await on_node_update(nid, "failed", None, str(exc), duration_ms)
                        raise

                    duration_sec = time.perf_counter() - started
                    duration_ms = int(duration_sec * 1000)
                    node_outputs[nid] = out
                    record_node_metric(node.type, "succeeded", duration_sec)
                    log.info(
                        "workflow.node.completed",
                        **{
                            "app.node.id": node.id,
                            "app.node.type": node.type,
                            "status": "succeeded",
                            "duration_ms": duration_ms,
                        },
                    )
                    if on_node_update:
                        await on_node_update(nid, "succeeded", out, None, duration_ms)

            try:
                await asyncio.gather(*(_exec(nid) for nid in layer))
            except Exception as exc:
                wf_span.record_exception(exc)
                wf_span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise

    final_context: dict[str, Any] = {
        "inputs": resolved_inputs,
        "nodes": {k: {"output": v} for k, v in node_outputs.items()},
        "secrets": secrets,
    }
    if spec.outputs:
        return {k: render_value(expr, final_context) for k, expr in spec.outputs.items()}
    return node_outputs
