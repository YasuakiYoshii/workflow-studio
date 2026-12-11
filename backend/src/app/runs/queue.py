"""Async dispatch layer with OTel Messaging (PRODUCER -> CONSUMER) context propagation."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from opentelemetry.trace import SpanKind

from app.shared.config import get_settings
from app.shared.telemetry import (
    extract_trace_context,
    get_tracer,
    inject_trace_carrier,
)

_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()


async def enqueue_run(
    run_id: str,
    local_executor: Callable[[str], Coroutine[Any, Any, None]],
) -> str:
    """Enqueue workflow execution and propagate W3C trace context into the worker."""
    settings = get_settings()
    tracer = get_tracer("app.messaging")
    system = "gcp_cloud_tasks" if settings.cloud_tasks_queue else "local_async"

    with tracer.start_as_current_span(
        "send workflow-runs",
        kind=SpanKind.PRODUCER,
        attributes={
            "messaging.system": system,
            "messaging.destination.name": "workflow-runs",
            "messaging.operation.type": "send",
            "messaging.message.id": run_id,
            "app.run.id": run_id,
        },
    ):
        carrier = inject_trace_carrier()
        if settings.cloud_tasks_queue and settings.worker_base_url:
            raise NotImplementedError(
                "Install google-cloud-tasks and wire CloudTasksClient.create_task() "
                f"for queue={settings.cloud_tasks_queue}"
            )

        async def _traced_consumer() -> None:
            ctx = extract_trace_context(carrier)
            with tracer.start_as_current_span(
                "process workflow-runs",
                context=ctx,
                kind=SpanKind.CONSUMER,
                attributes={
                    "messaging.system": "local_async",
                    "messaging.destination.name": "workflow-runs",
                    "messaging.operation.type": "process",
                    "messaging.message.id": run_id,
                    "app.run.id": run_id,
                },
            ):
                await local_executor(run_id)

        task = asyncio.create_task(_traced_consumer())
        _BACKGROUND_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_TASKS.discard)
        return "local_async"
