"""OpenTelemetry (Traces, Metrics) + structlog NDJSON logging with PII/secret redaction.

Implements `docs/observability-standard.md`:
- Vendor-neutral OTLP HTTP export (Aspire Dashboard / OTel Collector / GCP / Grafana)
- Automatic W3C trace_id/span_id correlation (+ GCP Cloud Logging fields when project ID is set)
- Recursive secret & PII redaction processor
- Low-cardinality GenAI & Workflow Golden Signal metrics
"""

from __future__ import annotations

import logging
import re
from typing import Any, cast

import structlog
from fastapi import FastAPI
from opentelemetry import logs as otel_logs
from opentelemetry import metrics, propagate, trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Tracer
from structlog.types import EventDict, WrappedLogger

from app.shared.config import get_settings

REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api_key",
        "apikey",
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "private_key",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Bearer\s+[A-Za-z0-9._\-+/=]+", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{20,}\b"),
)

_telemetry_initialized = False
_httpx_instrumented = False
_otel_log_emitter: otel_logs.Logger | None = None

_SEVERITY_MAP: dict[str, otel_logs.SeverityNumber] = {
    "DEBUG": otel_logs.SeverityNumber.DEBUG,
    "INFO": otel_logs.SeverityNumber.INFO,
    "WARNING": otel_logs.SeverityNumber.WARN,
    "WARN": otel_logs.SeverityNumber.WARN,
    "ERROR": otel_logs.SeverityNumber.ERROR,
    "CRITICAL": otel_logs.SeverityNumber.FATAL,
}

_token_counter: metrics.Counter | None = None
_genai_duration_hist: metrics.Histogram | None = None
_genai_cost_counter: metrics.Counter | None = None
_workflow_runs_counter: metrics.Counter | None = None
_node_duration_hist: metrics.Histogram | None = None


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower().replace("-", "_")
    if lowered in _SENSITIVE_KEYS:
        return True
    return any(marker in lowered for marker in ("password", "secret", "api_key", "private_key"))


def redact_sensitive_value(value: Any, key_hint: str | None = None) -> Any:
    """Recursively mask sensitive keys and secret token patterns."""
    if key_hint is not None and _is_sensitive_key(key_hint):
        return REDACTED
    if isinstance(value, str):
        masked = value
        for pattern in _SECRET_PATTERNS:
            masked = pattern.sub(REDACTED, masked)
        return masked
    if isinstance(value, dict):
        mapping = cast(dict[str, Any], value)
        return {str(k): redact_sensitive_value(v, key_hint=str(k)) for k, v in mapping.items()}
    if isinstance(value, list):
        seq = cast(list[Any], value)
        return [redact_sensitive_value(item) for item in seq]
    return value


def add_otel_and_resource_context(
    _logger: WrappedLogger,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    settings = get_settings()
    event_dict["severity"] = method_name.upper()
    event_dict.setdefault("service.name", settings.service_name)
    event_dict.setdefault("service.version", settings.service_version)
    event_dict.setdefault("deployment.environment.name", settings.app_env)

    if "event" in event_dict and "message" not in event_dict:
        event_dict["message"] = event_dict.pop("event")

    span = trace.get_current_span()
    span_ctx = span.get_span_context()
    if span_ctx.is_valid:
        trace_id = format(span_ctx.trace_id, "032x")
        span_id = format(span_ctx.span_id, "016x")
        event_dict["trace_id"] = trace_id
        event_dict["span_id"] = span_id
        event_dict["trace_flags"] = f"{int(span_ctx.trace_flags):02x}"
        if settings.firestore_project_id:
            event_dict["logging.googleapis.com/trace"] = (
                f"projects/{settings.firestore_project_id}/traces/{trace_id}"
            )
            event_dict["logging.googleapis.com/spanId"] = span_id

    return event_dict


def _redact_event_dict(
    _logger: WrappedLogger,
    _method_name: str,
    event_dict: EventDict,
) -> EventDict:
    return cast(EventDict, redact_sensitive_value(event_dict))


def _emit_to_otel_logs(
    _logger: WrappedLogger,
    _method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Forward already-redacted structured logs to OTLP LogExporter when configured."""
    if _otel_log_emitter is None:
        return event_dict
    severity_text = str(event_dict.get("severity", "INFO")).upper()
    severity_num = _SEVERITY_MAP.get(severity_text, otel_logs.SeverityNumber.INFO)
    body = str(event_dict.get("message", ""))
    attrs: dict[str, Any] = {}
    for k, v in event_dict.items():
        if k in ("message", "timestamp", "severity"):
            continue
        if isinstance(v, (str, bool, int, float)):
            attrs[k] = v
        elif v is not None:
            attrs[k] = str(v)
    _otel_log_emitter.emit(
        otel_logs.LogRecord(
            body=body,
            severity_text=severity_text,
            severity_number=severity_num,
            attributes=attrs,
        )
    )
    return event_dict


def _init_metrics() -> None:
    global _token_counter, _genai_duration_hist, _genai_cost_counter
    global _workflow_runs_counter, _node_duration_hist

    meter = metrics.get_meter("workflow-studio", version=get_settings().service_version)
    _token_counter = meter.create_counter(
        name="gen_ai.client.token.usage",
        unit="{token}",
        description="Number of input/output tokens consumed by GenAI operations",
    )
    _genai_duration_hist = meter.create_histogram(
        name="gen_ai.client.operation.duration",
        unit="s",
        description="Latency of GenAI model operations",
    )
    _genai_cost_counter = meter.create_counter(
        name="app.gen_ai.cost.usd",
        unit="USD",
        description="Estimated GenAI spend in USD",
    )
    _workflow_runs_counter = meter.create_counter(
        name="app.workflow.runs.total",
        unit="{run}",
        description="Total workflow executions partitioned by outcome status",
    )
    _node_duration_hist = meter.create_histogram(
        name="app.workflow.node.duration",
        unit="s",
        description="Execution latency of workflow nodes by node type",
    )


def configure_telemetry(app: FastAPI | None = None) -> None:
    """Initialize OTel Tracer/Meter providers, structlog NDJSON logging, and instrumentation."""
    global _telemetry_initialized, _httpx_instrumented, _otel_log_emitter
    settings = get_settings()

    if not _telemetry_initialized:
        resource = Resource.create(
            {
                "service.name": settings.service_name,
                "service.version": settings.service_version,
                "service.namespace": "workflow-studio",
                "deployment.environment.name": settings.app_env,
            }
        )

        tracer_provider = TracerProvider(resource=resource)
        endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
        if endpoint:
            tracer_provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
            )
            metric_reader = PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics")
            )
            meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
            logger_provider = LoggerProvider(resource=resource)
            logger_provider.add_log_record_processor(
                BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{endpoint}/v1/logs"))
            )
            otel_logs.set_logger_provider(logger_provider)
            _otel_log_emitter = logger_provider.get_logger(
                "workflow-studio", version=settings.service_version
            )
        else:
            meter_provider = MeterProvider(resource=resource)

        trace.set_tracer_provider(tracer_provider)
        metrics.set_meter_provider(meter_provider)
        _init_metrics()

        level_num = getattr(logging, settings.log_level.upper(), logging.INFO)
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
                add_otel_and_resource_context,
                _redact_event_dict,
                _emit_to_otel_logs,
                structlog.processors.format_exc_info,
                structlog.processors.JSONRenderer(ensure_ascii=False),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(level_num),
            logger_factory=structlog.PrintLoggerFactory(),
            cache_logger_on_first_use=False,
        )
        _telemetry_initialized = True

    if not _httpx_instrumented:
        HTTPXClientInstrumentor().instrument()
        _httpx_instrumented = True

    if app is not None:
        FastAPIInstrumentor.instrument_app(app, excluded_urls="/health")


def get_tracer(name: str = "app") -> Tracer:
    return trace.get_tracer(name)


def get_logger(name: str = "app") -> Any:
    return structlog.get_logger(name)


def inject_trace_carrier() -> dict[str, str]:
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier


def extract_trace_context(carrier: dict[str, str] | None) -> Any:
    return propagate.extract(carrier or {})


def record_genai_metrics(
    *,
    provider: str,
    operation: str,
    model: str,
    duration_sec: float,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: float | None = None,
    error_type: str | None = None,
) -> None:
    """Record low-cardinality OTel GenAI metrics."""
    base_attrs: dict[str, str] = {
        "gen_ai.provider.name": provider,
        "gen_ai.operation.name": operation,
        "gen_ai.request.model": model,
    }
    if error_type:
        base_attrs["error.type"] = error_type

    if _genai_duration_hist is not None:
        _genai_duration_hist.record(duration_sec, attributes=base_attrs)
    if _token_counter is not None:
        if input_tokens is not None and input_tokens > 0:
            _token_counter.add(
                input_tokens,
                attributes={**base_attrs, "gen_ai.token.type": "input"},
            )
        if output_tokens is not None and output_tokens > 0:
            _token_counter.add(
                output_tokens,
                attributes={**base_attrs, "gen_ai.token.type": "output"},
            )
    if _genai_cost_counter is not None and cost_usd is not None and cost_usd > 0:
        _genai_cost_counter.add(
            cost_usd,
            attributes={"gen_ai.provider.name": provider, "gen_ai.request.model": model},
        )


def record_workflow_run_metric(status: str) -> None:
    if _workflow_runs_counter is not None:
        _workflow_runs_counter.add(1, attributes={"status": status})


def record_node_metric(node_type: str, status: str, duration_sec: float) -> None:
    if _node_duration_hist is not None:
        _node_duration_hist.record(
            duration_sec,
            attributes={"app.node.type": node_type, "status": status},
        )


def emit_audit_log(event_name: str, outcome: str, **attrs: Any) -> None:
    """Emit a structured security/audit event (`event.category='audit'`)."""
    log = get_logger("audit")
    log.info(
        event_name,
        **{
            "event.category": "audit",
            "event.name": event_name,
            "event.outcome": outcome,
            **attrs,
        },
    )
