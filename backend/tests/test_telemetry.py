from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.mcp import server as mcp_server
from app.shared.config import get_settings
from app.shared.store import LocalJsonStore, set_store
from app.shared.telemetry import (
    REDACTED,
    configure_telemetry,
    get_tracer,
    redact_sensitive_value,
)


def test_secret_and_pii_redaction() -> None:
    sample: dict[str, Any] = {
        "Authorization": "Bearer super_secret_token_123",
        "headers": {
            "X-API-Key": "my-raw-key",
            "Content-Type": "application/json",
        },
        "message": (
            "Failed calling sk-ant-api03-abcdefghijklmno "
            "with AIzaSyAbCdEfGhIjKlMnOpQrStUvWx"
        ),
        "nested": [{"user_password": "p@ss", "safe": "ok"}],
    }
    redacted = redact_sensitive_value(sample)
    assert redacted["Authorization"] == REDACTED
    assert redacted["headers"]["X-API-Key"] == REDACTED
    assert redacted["headers"]["Content-Type"] == "application/json"
    assert "sk-ant" not in redacted["message"]
    assert "AIzaSy" not in redacted["message"]
    assert redacted["nested"][0]["user_password"] == REDACTED
    assert redacted["nested"][0]["safe"] == "ok"


def test_otel_spans_emitted_for_mcp_and_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "mock")
    get_settings.cache_clear()
    configure_telemetry()

    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    set_store(LocalJsonStore(tmp_path))
    workflows = mcp_server.list_workflows()
    assert len(workflows) >= 1

    spans = exporter.get_finished_spans()
    names = {s.name for s in spans}
    assert "tools/call list_workflows" in names
    assert "LIST workflows" in names

    mcp_span = next(s for s in spans if s.name == "tools/call list_workflows")
    assert mcp_span.attributes is not None
    assert mcp_span.attributes.get("mcp.method.name") == "tools/call"
    assert mcp_span.attributes.get("gen_ai.operation.name") == "execute_tool"
    assert mcp_span.attributes.get("gen_ai.tool.name") == "list_workflows"


def test_trace_correlation_in_gcp_log_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESTORE_PROJECT_ID", "demo-gcp-proj")
    get_settings.cache_clear()
    configure_telemetry()

    from app.shared.telemetry import add_otel_and_resource_context

    with get_tracer("test").start_as_current_span("sample.op"):
        event = add_otel_and_resource_context(None, "info", {"event": "hello"})
        assert event["severity"] == "INFO"
        assert event["message"] == "hello"
        assert len(str(event["trace_id"])) == 32
        assert len(str(event["span_id"])) == 16
        assert str(event["logging.googleapis.com/trace"]).startswith(
            "projects/demo-gcp-proj/traces/"
        )
    get_settings.cache_clear()
