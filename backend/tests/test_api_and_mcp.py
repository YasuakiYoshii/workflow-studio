from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.assistant import agent as assistant_agent
from app.engine.nodes import agent as engine_agent
from app.main import create_app
from app.mcp import server as mcp_server
from app.shared.claude_client import ClaudeRunOutput, sanitize_json_schema_for_claude
from app.shared.config import get_settings
from app.shared.store import LocalJsonStore, set_store


@pytest.fixture(autouse=True)
def _use_mock_llm_backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LLM_BACKEND", "mock")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_workflow_crud_and_sync_run(tmp_path: Path) -> None:
    set_store(LocalJsonStore(tmp_path))
    app = create_app()
    client = TestClient(app)

    # Starter workflow seeded automatically
    list_resp = client.get("/api/workflows")
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == "wf_starter_demo"

    # Save a lightweight agent-only workflow and run with wait=True (mock agent mode)
    save_resp = client.post(
        "/api/workflows",
        json={
            "id": "wf_quick_test",
            "spec": {
                "name": "Quick Agent Flow",
                "inputs": {"topic": {"type": "string", "required": True}},
                "nodes": [
                    {
                        "id": "agent_1",
                        "type": "agent",
                        "label": "Mock Agent",
                        "user_prompt": "Explain {{ inputs.topic }}",
                    }
                ],
                "edges": [],
                "outputs": {"answer": "{{ nodes.agent_1.output.text }}"},
            },
        },
    )
    assert save_resp.status_code == 200

    # Export YAML
    yaml_resp = client.get("/api/workflows/wf_quick_test/yaml")
    assert yaml_resp.status_code == 200
    assert "Quick Agent Flow" in yaml_resp.text

    # Run via REST
    run_resp = client.post(
        "/api/runs",
        json={"workflow_id": "wf_quick_test", "inputs": {"topic": "VSA"}, "wait": True},
    )
    assert run_resp.status_code == 202
    run_data = run_resp.json()
    assert run_data["status"] == "succeeded"
    assert "VSA" in run_data["outputs"]["answer"]

    # Verify MCP tool functions delegate cleanly to public facades
    mcp_list = mcp_server.list_workflows()
    assert any(w["id"] == "wf_quick_test" for w in mcp_list)
    mcp_run = mcp_server.get_run_result(run_data["id"])
    assert mcp_run["status"] == "succeeded"


def test_assistant_chat_stream_and_threads(tmp_path: Path) -> None:
    set_store(LocalJsonStore(tmp_path))
    app = create_app()
    client = TestClient(app)

    # Stream chat via Vercel AI Data Stream Protocol
    chat_resp = client.post(
        "/api/assistant/chat",
        json={
            "id": "thread_wf_starter_demo",
            "trigger": "submit-message",
            "workflow_id": "wf_starter_demo",
            "messages": [
                {
                    "id": "msg_1",
                    "role": "user",
                    "parts": [{"type": "text", "text": "条件分岐のあるワークフローを作って"}],
                }
            ],
        },
    )
    assert chat_resp.status_code == 200
    body_text = chat_resp.text
    assert "propose_workflow_spec" in body_text
    assert "キャンバスに適用" in body_text

    # Persist and reload thread history
    sample_msg = {"id": "m1", "role": "user", "parts": [{"type": "text", "text": "hi"}]}
    save_res = client.put(
        "/api/assistant/threads/wf_starter_demo",
        json={"messages": [sample_msg]},
    )
    assert save_res.status_code == 200
    get_res = client.get("/api/assistant/threads/wf_starter_demo")
    assert get_res.status_code == 200
    assert len(get_res.json()["messages"]) == 1


def test_workflow_rename_versions_and_rollback(tmp_path: Path) -> None:
    set_store(LocalJsonStore(tmp_path))
    app = create_app()
    client = TestClient(app)

    v1_wf = client.get("/api/workflows/wf_starter_demo").json()
    original_name = v1_wf["spec"]["name"]
    assert v1_wf["version"] == 1

    rename_res = client.patch(
        "/api/workflows/wf_starter_demo/rename",
        json={"name": "マイニュース要約フロー"},
    )
    assert rename_res.status_code == 200
    assert rename_res.json()["version"] == 2
    assert rename_res.json()["spec"]["name"] == "マイニュース要約フロー"

    versions = client.get("/api/workflows/wf_starter_demo/versions").json()
    assert [v["version"] for v in versions] == [2, 1]

    rb_res = client.post("/api/workflows/wf_starter_demo/rollback/1")
    assert rb_res.status_code == 200
    assert rb_res.json()["version"] == 3
    assert rb_res.json()["spec"]["name"] == original_name


def test_claude_sdk_backend_wiring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Claude Agent SDK backend path for both AgentNode and Assistant Chat."""
    set_store(LocalJsonStore(tmp_path))
    monkeypatch.setenv("LLM_BACKEND", "claude_sdk")
    get_settings.cache_clear()

    async def _fake_claude_query(**kwargs: Any) -> ClaudeRunOutput:
        if kwargs.get("json_schema"):
            assert kwargs.get("model") == "claude-haiku-5-5"
            return ClaudeRunOutput(
                text="",
                structured_output={
                    "reply": "Claude SDK からの回答です。",
                    "proposal": {
                        "summary": "Claude提案フロー",
                        "spec": {
                            "schema_version": "1.0",
                            "name": "Claude Generated",
                            "nodes": [
                                {
                                    "id": "a1",
                                    "type": "agent",
                                    "label": "Claude Node",
                                    "model": "sonnet",
                                    "user_prompt": "Hi",
                                }
                            ],
                            "edges": [],
                            "outputs": {"out": "{{ nodes.a1.output.text }}"},
                        },
                    },
                },
                model="sonnet",
                session_id="sess_test",
                cost_usd=0.001,
                usage={"input_tokens": 10, "output_tokens": 20},
            )
        return ClaudeRunOutput(
            text="Claude SDK agent node output!",
            structured_output=None,
            model="sonnet",
            session_id="sess_node",
            cost_usd=0.001,
            usage={"input_tokens": 5, "output_tokens": 8},
        )

    monkeypatch.setattr(engine_agent, "run_claude_query", _fake_claude_query)
    monkeypatch.setattr(assistant_agent, "run_claude_query", _fake_claude_query)

    app = create_app()
    client = TestClient(app)

    # 1. Chat stream emits both tool call proposal and reply
    chat_resp = client.post(
        "/api/assistant/chat",
        json={
            "id": "thread_wf_starter_demo",
            "trigger": "submit-message",
            "workflow_id": "wf_starter_demo",
            "messages": [
                {"id": "m1", "role": "user", "parts": [{"type": "text", "text": "作って"}]}
            ],
        },
    )
    assert chat_resp.status_code == 200
    assert "propose_workflow_spec" in chat_resp.text
    assert "Claude SDK からの回答です。" in chat_resp.text

    # 2. AgentNode runs through Claude SDK path
    client.post(
        "/api/workflows",
        json={
            "id": "wf_claude_node",
            "spec": {
                "name": "Claude Node Test",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "agent",
                        "model": "sonnet",
                        "user_prompt": "hello",
                    }
                ],
                "edges": [],
                "outputs": {"text": "{{ nodes.n1.output.text }}"},
            },
        },
    )
    run_resp = client.post(
        "/api/runs",
        json={"workflow_id": "wf_claude_node", "inputs": {}, "wait": True},
    )
    assert run_resp.status_code == 202
    assert run_resp.json()["status"] == "succeeded"
    assert run_resp.json()["outputs"]["text"] == "Claude SDK agent node output!"

    # 3. Ensure OpenAPI discriminator is stripped for Ajv strict JSON Schema
    sanitized = sanitize_json_schema_for_claude(
        assistant_agent.ClaudeAssistantTurnOutput.model_json_schema()
    )
    assert '"discriminator"' not in str(sanitized) and "'discriminator'" not in str(sanitized)
