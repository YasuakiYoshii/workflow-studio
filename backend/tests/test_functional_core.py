from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.engine.core.planner import build_execution_layers
from app.engine.core.template import evaluate_condition, render_value
from app.workflows.schema import (
    AgentNode,
    ConditionNode,
    PythonNode,
    WorkflowEdge,
    WorkflowSpec,
)


def test_topological_parallel_layers() -> None:
    spec = WorkflowSpec(
        name="Parallel Test",
        nodes=[
            PythonNode(id="a", code="result = 1"),
            PythonNode(id="b", code="result = 2"),
            PythonNode(id="c", code="result = 3"),
            AgentNode(id="d", user_prompt="{{ nodes.b.output }} {{ nodes.c.output }}"),
        ],
        edges=[
            WorkflowEdge(source="a", target="b"),
            WorkflowEdge(source="a", target="c"),
            WorkflowEdge(source="b", target="d"),
            WorkflowEdge(source="c", target="d"),
        ],
    )
    layers = build_execution_layers(spec)
    assert layers[0] == ["a"]
    assert set(layers[1]) == {"b", "c"}
    assert layers[2] == ["d"]


def test_cycle_detection_rejects_invalid_dag() -> None:
    with pytest.raises(ValidationError, match="cycle"):
        WorkflowSpec(
            name="Cyclic",
            nodes=[
                PythonNode(id="n1", code="result = 1"),
                PythonNode(id="n2", code="result = 2"),
            ],
            edges=[
                WorkflowEdge(source="n1", target="n2"),
                WorkflowEdge(source="n2", target="n1"),
            ],
        )


def test_yaml_roundtrip() -> None:
    spec = WorkflowSpec(
        name="YAML Roundtrip",
        nodes=[
            ConditionNode(id="check", expression="{{ inputs.score }} >= 80"),
            AgentNode(id="reply", user_prompt="OK"),
        ],
        edges=[WorkflowEdge(source="check", target="reply", condition="true")],
    )
    yaml_text = spec.to_yaml()
    restored = WorkflowSpec.from_yaml(yaml_text)
    assert restored == spec


def test_template_interpolation_preserves_types_and_evaluates_conditions() -> None:
    ctx = {
        "inputs": {"score": 90, "tags": ["ai", "mcp"]},
        "nodes": {"step1": {"output": {"count": 3, "label": "ok"}}},
    }
    assert render_value("{{ inputs.tags }}", ctx) == ["ai", "mcp"]
    assert render_value("count={{ nodes.step1.output.count }}", ctx) == "count=3"
    expr = "{{ inputs.score }} >= 80 and {{ nodes.step1.output.count }} == 3"
    assert evaluate_condition(expr, ctx)
    assert not evaluate_condition("{{ inputs.score }} < 50", ctx)
