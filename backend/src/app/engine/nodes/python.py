from __future__ import annotations

from typing import Any

import httpx

from app.engine.core.template import render_value
from app.shared.config import get_settings
from app.workflows.schema import PythonNode


async def execute_python_node(node: PythonNode, context: dict[str, Any]) -> dict[str, Any]:
    """Delegate untrusted Python execution to the isolated sandbox service."""
    rendered_inputs = render_value(node.inputs, context)
    settings = get_settings()

    async with httpx.AsyncClient(timeout=node.timeout_sec + 5) as client:
        resp = await client.post(
            f"{settings.sandbox_url.rstrip('/')}/execute",
            json={
                "code": node.code,
                "inputs": rendered_inputs,
                "timeout_sec": node.timeout_sec,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    if not data.get("ok"):
        raise RuntimeError(data.get("error") or "Sandbox execution failed")

    return {
        "result": data.get("result"),
        "stdout": data.get("stdout", ""),
    }
