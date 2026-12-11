from __future__ import annotations

from typing import Any

from app.engine.core.template import evaluate_condition
from app.workflows.schema import ConditionNode


async def execute_condition_node(node: ConditionNode, context: dict[str, Any]) -> dict[str, Any]:
    matched = evaluate_condition(node.expression, context)
    return {"matched": matched, "branch": "true" if matched else "false"}
