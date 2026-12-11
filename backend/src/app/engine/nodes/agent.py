from __future__ import annotations

from typing import Any

import httpx

from app.engine.core.template import render_value
from app.shared.claude_client import run_claude_query
from app.shared.config import get_settings
from app.workflows.schema import AgentNode


async def execute_agent_node(node: AgentNode, context: dict[str, Any]) -> dict[str, Any]:
    """Run an AI Agent node via Claude Agent SDK, OpenAI-compatible API, or local mock."""
    system_prompt = str(render_value(node.system_prompt, context))
    user_prompt = str(render_value(node.user_prompt, context))
    settings = get_settings()

    if settings.llm_backend == "claude_sdk":
        result = await run_claude_query(
            prompt=user_prompt,
            system_prompt=system_prompt,
            model=node.model,
            allowed_tools=node.tools,
            max_turns=node.max_steps,
        )
        return {
            "text": result.text,
            "model": result.model,
            "session_id": result.session_id,
            "cost_usd": result.cost_usd,
            "usage": result.usage,
            "backend": "claude_sdk",
            "mock": False,
        }

    if settings.llm_backend == "openai_compat" and settings.llm_api_key:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                json={
                    "model": node.model or settings.llm_default_model,
                    "messages": messages,
                    "temperature": node.temperature,
                },
            )
            resp.raise_for_status()
            payload = resp.json()

        text = payload["choices"][0]["message"]["content"]
        return {
            "text": text,
            "model": payload.get("model", node.model),
            "usage": payload.get("usage"),
            "backend": "openai_compat",
            "mock": False,
        }

    preview = user_prompt[:300]
    return {
        "text": (
            f"[Local Mock Response | model={node.model}]\n"
            f"モックモードで応答しています。\n\n"
            f"受信プロンプト:\n{preview}"
        ),
        "model": node.model,
        "backend": "mock",
        "mock": True,
    }
