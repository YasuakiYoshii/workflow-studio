from __future__ import annotations

from typing import Any, cast

import httpx

from app.engine.core.template import render_value
from app.workflows.schema import HttpNode


async def execute_http_node(node: HttpNode, context: dict[str, Any]) -> dict[str, Any]:
    url = str(render_value(node.url, context))
    headers = {k: str(render_value(v, context)) for k, v in node.headers.items()}
    body: Any = render_value(node.body, context) if node.body is not None else None

    json_payload: Any = cast(Any, body) if isinstance(body, (dict, list)) else None
    text_payload: str | None = body if isinstance(body, str) else None

    async with httpx.AsyncClient(timeout=node.timeout_sec) as client:
        response = await client.request(
            method=node.method,
            url=url,
            headers=headers,
            json=json_payload,
            content=text_payload,
        )

    parsed_body: Any
    try:
        parsed_body = response.json()
    except Exception:
        parsed_body = response.text

    return {
        "status_code": response.status_code,
        "ok": response.is_success,
        "body": parsed_body,
    }
