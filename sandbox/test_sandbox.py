from __future__ import annotations

from fastapi.testclient import TestClient

from main import app


def test_sandbox_executes_python_safely() -> None:
    client = TestClient(app)
    resp = client.post(
        "/execute",
        json={
            "code": "nums = inputs['nums']\nprint('sum!')\nresult = sum(nums)",
            "inputs": {"nums": [10, 20, 30]},
            "timeout_sec": 5,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["result"] == 60
    assert "sum!" in data["stdout"]


def test_sandbox_enforces_timeout() -> None:
    client = TestClient(app)
    resp = client.post(
        "/execute",
        json={"code": "import time\ntime.sleep(3)", "inputs": {}, "timeout_sec": 1},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is False
    assert "timed out" in (data["error"] or "")
