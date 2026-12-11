"""Shared async client wrapping Anthropic's `claude-agent-sdk`."""

from __future__ import annotations

import asyncio
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    query,
)
from opentelemetry.trace import SpanKind, Status, StatusCode

from app.shared.config import get_settings
from app.shared.telemetry import get_logger, get_tracer, record_genai_metrics

_CLAUDE_MODEL_PREFIXES = ("claude-", "sonnet", "haiku", "opus")
_semaphore_cache: tuple[int, asyncio.Semaphore] | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore_cache
    limit = max(1, get_settings().claude_max_concurrency)
    if _semaphore_cache is None or _semaphore_cache[0] != limit:
        _semaphore_cache = (limit, asyncio.Semaphore(limit))
    return _semaphore_cache[1]


def _resolve_cli_path() -> str | None:
    configured = get_settings().claude_cli_path.strip()
    if configured:
        return configured
    found = shutil.which("claude")
    if found:
        return found
    home_candidate = Path.home() / ".local" / "bin" / "claude"
    if home_candidate.exists():
        return str(home_candidate)
    return None


def normalize_claude_model(model: str | None) -> str:
    """Use requested Claude model if valid, otherwise fall back to configured default."""
    candidate = (model or "").strip()
    if candidate and candidate.lower().startswith(_CLAUDE_MODEL_PREFIXES):
        return candidate
    return get_settings().claude_default_model


@dataclass
class ClaudeRunOutput:
    text: str
    structured_output: Any
    model: str
    session_id: str | None
    cost_usd: float | None
    usage: dict[str, Any] | None


def sanitize_json_schema_for_claude(schema: Any) -> Any:
    """Strip OpenAPI-only keywords (like `discriminator`) rejected by Ajv strict mode."""
    if isinstance(schema, dict):
        mapping = cast(dict[str, Any], schema)
        return {
            str(k): sanitize_json_schema_for_claude(v)
            for k, v in mapping.items()
            if k != "discriminator"
        }
    if isinstance(schema, list):
        seq = cast(list[Any], schema)
        return [sanitize_json_schema_for_claude(item) for item in seq]
    return schema


async def run_claude_query(
    *,
    prompt: str,
    system_prompt: str = "",
    model: str | None = None,
    allowed_tools: list[str] | None = None,
    max_turns: int = 3,
    json_schema: dict[str, Any] | None = None,
) -> ClaudeRunOutput:
    """Execute a headless Claude Agent SDK turn with concurrency protection."""
    resolved_model = normalize_claude_model(model)
    cli_path = _resolve_cli_path()

    use_tools = allowed_tools if allowed_tools else []
    cleaned_schema = sanitize_json_schema_for_claude(json_schema) if json_schema else None
    stderr_lines: list[str] = []

    options = ClaudeAgentOptions(
        model=resolved_model,
        system_prompt=system_prompt or None,
        tools=use_tools,
        allowed_tools=use_tools,
        permission_mode="dontAsk",
        max_turns=max(1, max_turns),
        cli_path=cli_path,
        output_format={"type": "json_schema", "schema": cleaned_schema}
        if cleaned_schema
        else None,
        setting_sources=[],
        stderr=stderr_lines.append,
    )

    text_chunks: list[str] = []
    final_result: ResultMessage | None = None
    started = time.perf_counter()
    tracer = get_tracer("app.genai")
    log = get_logger("app.genai")
    settings = get_settings()

    with tracer.start_as_current_span(
        f"chat {resolved_model}",
        kind=SpanKind.CLIENT,
        attributes={
            "gen_ai.provider.name": "anthropic",
            "gen_ai.operation.name": "chat",
            "gen_ai.request.model": resolved_model,
            "app.llm.backend": "claude_sdk",
        },
    ) as span:
        if settings.otel_capture_genai_content:
            span.add_event("gen_ai.user.message", {"content": prompt[:2000]})

        try:
            async with _get_semaphore():
                async for message in query(prompt=prompt, options=options):
                    if isinstance(message, AssistantMessage):
                        for block in message.content:
                            if isinstance(block, TextBlock) and block.text:
                                text_chunks.append(block.text)
                    elif isinstance(message, ResultMessage):
                        final_result = message
        except Exception as exc:
            duration_sec = time.perf_counter() - started
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            span.set_attribute("error.type", type(exc).__name__)
            record_genai_metrics(
                provider="anthropic",
                operation="chat",
                model=resolved_model,
                duration_sec=duration_sec,
                error_type=type(exc).__name__,
            )
            stderr_detail = "\n".join(stderr_lines).strip()
            log.error(
                "genai.chat.failed",
                **{
                    "gen_ai.provider.name": "anthropic",
                    "gen_ai.request.model": resolved_model,
                    "error.type": type(exc).__name__,
                    "duration_ms": int(duration_sec * 1000),
                    "stderr": stderr_detail[:1000],
                },
            )
            if stderr_detail:
                raise RuntimeError(f"Claude Agent SDK failed: {stderr_detail}") from exc
            raise

        duration_sec = time.perf_counter() - started
        if final_result and final_result.is_error:
            detail = final_result.result or ", ".join(final_result.errors or []) or "Unknown error"
            err = RuntimeError(f"Claude Agent SDK error: {detail}")
            span.record_exception(err)
            span.set_status(Status(StatusCode.ERROR, detail))
            span.set_attribute("error.type", "ClaudeSDKResultError")
            record_genai_metrics(
                provider="anthropic",
                operation="chat",
                model=resolved_model,
                duration_sec=duration_sec,
                error_type="ClaudeSDKResultError",
            )
            raise err

        combined_text = (
            (final_result.result if final_result and final_result.result else "")
            or "\n".join(text_chunks).strip()
        )
        usage = final_result.usage if final_result else None
        in_tokens = int(usage["input_tokens"]) if usage and "input_tokens" in usage else None
        out_tokens = int(usage["output_tokens"]) if usage and "output_tokens" in usage else None
        cost_usd = final_result.total_cost_usd if final_result else None

        if in_tokens is not None:
            span.set_attribute("gen_ai.usage.input_tokens", in_tokens)
        if out_tokens is not None:
            span.set_attribute("gen_ai.usage.output_tokens", out_tokens)
        if cost_usd is not None:
            span.set_attribute("app.gen_ai.cost.usd", cost_usd)
        if final_result and final_result.session_id:
            span.set_attribute("gen_ai.conversation.id", final_result.session_id)
        if settings.otel_capture_genai_content and combined_text:
            span.add_event("gen_ai.assistant.message", {"content": combined_text[:2000]})

        record_genai_metrics(
            provider="anthropic",
            operation="chat",
            model=resolved_model,
            duration_sec=duration_sec,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            cost_usd=cost_usd,
        )
        log.info(
            "genai.chat.completed",
            **{
                "gen_ai.provider.name": "anthropic",
                "gen_ai.request.model": resolved_model,
                "gen_ai.usage.input_tokens": in_tokens,
                "gen_ai.usage.output_tokens": out_tokens,
                "app.gen_ai.cost.usd": cost_usd,
                "duration_ms": int(duration_sec * 1000),
            },
        )

    return ClaudeRunOutput(
        text=combined_text,
        structured_output=final_result.structured_output if final_result else None,
        model=resolved_model,
        session_id=final_result.session_id if final_result else None,
        cost_usd=cost_usd,
        usage=usage,
    )
