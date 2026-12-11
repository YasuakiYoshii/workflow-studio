"""Isolated Python execution service with OTel tracing + structured NDJSON logging.

Deploy on Cloud Run (1st gen / gVisor) with:
- Zero IAM permissions service account
- No secrets in environment variables
- Internal-only ingress (IAM invoker granted only to backend service)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from typing import Any

import structlog
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field
from structlog.types import EventDict, WrappedLogger


def _inject_trace_fields(
    _logger: WrappedLogger,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    event_dict["severity"] = method_name.upper()
    event_dict.setdefault("service.name", "workflow-studio-sandbox")
    event_dict.setdefault("service.version", "0.1.0")
    if "event" in event_dict and "message" not in event_dict:
        event_dict["message"] = event_dict.pop("event")
    span_ctx = trace.get_current_span().get_span_context()
    if span_ctx.is_valid:
        event_dict["trace_id"] = format(span_ctx.trace_id, "032x")
        event_dict["span_id"] = format(span_ctx.span_id, "016x")
    return event_dict


def _setup_observability(fastapi_app: FastAPI) -> None:
    resource = Resource.create(
        {
            "service.name": "workflow-studio-sandbox",
            "service.version": "0.1.0",
            "service.namespace": "workflow-studio",
            "deployment.environment.name": os.getenv("APP_ENV", "local"),
        }
    )
    provider = TracerProvider(resource=resource)
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").rstrip("/")
    if endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
        )
    trace.set_tracer_provider(provider)
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
            _inject_trace_fields,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
    FastAPIInstrumentor.instrument_app(fastapi_app, excluded_urls="/health")


app = FastAPI(title="Workflow Studio Python Sandbox", version="0.1.0")
_setup_observability(app)
log = structlog.get_logger("sandbox")
tracer = trace.get_tracer("sandbox")


class ExecuteRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=50_000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    timeout_sec: int = Field(default=30, ge=1, le=120)


class ExecuteResponse(BaseModel):
    ok: bool
    result: Any = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


_HARNESS = textwrap.dedent(
    """
    import contextlib
    import io
    import json
    import sys

    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    except Exception:
        pass

    payload = json.loads(sys.stdin.read())
    user_code = payload["code"]
    namespace = {"inputs": payload.get("inputs", {}), "result": None}
    buf = io.StringIO()

    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(user_code, "<workflow_python_node>", "exec"), namespace)
        out = {"ok": True, "result": namespace.get("result"), "stdout": buf.getvalue()}
    except Exception as exc:
        out = {
            "ok": False,
            "result": None,
            "stdout": buf.getvalue(),
            "error": f"{type(exc).__name__}: {exc}",
        }

    sys.stdout.write(json.dumps(out, ensure_ascii=False, default=str))
    """
).strip()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/execute", response_model=ExecuteResponse)
def execute_code(req: ExecuteRequest) -> ExecuteResponse:
    started = time.perf_counter()
    payload = json.dumps({"code": req.code, "inputs": req.inputs}, ensure_ascii=False)

    with tracer.start_as_current_span(
        "execute_tool python_sandbox",
        attributes={
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": "python_sandbox",
            "app.sandbox.timeout_sec": req.timeout_sec,
        },
    ) as span:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", _HARNESS],
                input=payload,
                text=True,
                capture_output=True,
                timeout=req.timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired:
            duration_ms = int((time.perf_counter() - started) * 1000)
            span.set_status(Status(StatusCode.ERROR, "Sandbox timeout"))
            span.set_attribute("error.type", "SandboxTimeoutError")
            log.warning(
                "sandbox.execution.timeout",
                **{
                    "event.category": "audit",
                    "app.sandbox.timeout_sec": req.timeout_sec,
                    "duration_ms": duration_ms,
                },
            )
            return ExecuteResponse(
                ok=False,
                error=f"Execution timed out after {req.timeout_sec}s",
            )

        span.set_attribute("app.sandbox.exit_code", proc.returncode)
        duration_ms = int((time.perf_counter() - started) * 1000)

        if not proc.stdout.strip():
            span.set_status(Status(StatusCode.ERROR, "Empty sandbox output"))
            log.error(
                "sandbox.execution.failed",
                **{"app.sandbox.exit_code": proc.returncode, "duration_ms": duration_ms},
            )
            return ExecuteResponse(
                ok=False,
                stderr=proc.stderr,
                error=proc.stderr.strip() or f"Sandbox exited with code {proc.returncode}",
            )

        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            span.set_status(Status(StatusCode.ERROR, "Invalid JSON output"))
            return ExecuteResponse(
                ok=False,
                stdout=proc.stdout,
                stderr=proc.stderr,
                error="Sandbox produced non-JSON output",
            )

        ok = bool(parsed.get("ok", False))
        if not ok:
            span.set_status(Status(StatusCode.ERROR, str(parsed.get("error", ""))))
        log.info(
            "sandbox.execution.completed",
            **{
                "ok": ok,
                "app.sandbox.exit_code": proc.returncode,
                "duration_ms": duration_ms,
            },
        )
        return ExecuteResponse(
            ok=ok,
            result=parsed.get("result"),
            stdout=str(parsed.get("stdout", "")),
            stderr=proc.stderr,
            error=parsed.get("error"),
        )
