"""Functional Core: pure topological planner for parallel batch execution."""

from __future__ import annotations

from collections import deque

from app.workflows.schema import WorkflowSpec


def build_execution_layers(spec: WorkflowSpec) -> list[list[str]]:
    """Group DAG nodes into topological layers where nodes in a layer can run in parallel."""
    in_degree: dict[str, int] = {node.id: 0 for node in spec.nodes}
    children: dict[str, list[str]] = {node.id: [] for node in spec.nodes}

    for edge in spec.edges:
        children[edge.source].append(edge.target)
        in_degree[edge.target] += 1

    ready: deque[str] = deque(nid for nid, deg in in_degree.items() if deg == 0)
    layers: list[list[str]] = []
    visited = 0

    while ready:
        layer = list(ready)
        ready.clear()
        layers.append(layer)
        visited += len(layer)

        next_ready: list[str] = []
        for nid in layer:
            for child in children[nid]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_ready.append(child)
        ready.extend(next_ready)

    if visited != len(spec.nodes):
        raise ValueError("Cannot plan execution: workflow contains a cycle")

    return layers
