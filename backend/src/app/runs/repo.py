from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.runs.schema import NodeRunState, NodeStatus, RunRecord, RunStatus
from app.shared.store import get_store

COLLECTION = "runs"


def create_run_record(
    workflow_id: str,
    workflow_version: int,
    node_ids: list[str],
    inputs: dict[str, Any],
) -> RunRecord:
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    record = RunRecord(
        id=run_id,
        workflow_id=workflow_id,
        workflow_version=workflow_version,
        status="queued",
        inputs=inputs,
        node_states={nid: NodeRunState(status="pending") for nid in node_ids},
        created_at=datetime.now(UTC),
    )
    get_store().put(COLLECTION, run_id, record.model_dump(mode="json"))
    return record


def get_run_record(run_id: str) -> RunRecord | None:
    doc = get_store().get(COLLECTION, run_id)
    if doc is None:
        return None
    return RunRecord.model_validate(doc)


def list_run_records(workflow_id: str | None = None, limit: int = 30) -> list[RunRecord]:
    records = [RunRecord.model_validate(doc) for doc in get_store().list_all(COLLECTION)]
    if workflow_id:
        records = [r for r in records if r.workflow_id == workflow_id]
    records.sort(key=lambda r: r.created_at, reverse=True)
    return records[:limit]


def update_run_status(
    run_id: str,
    status: RunStatus,
    outputs: dict[str, Any] | None = None,
    error: str | None = None,
) -> RunRecord | None:
    record = get_run_record(run_id)
    if record is None:
        return None
    finished_at = datetime.now(UTC) if status in ("succeeded", "failed") else record.finished_at
    updated = record.model_copy(
        update={
            "status": status,
            "outputs": outputs if outputs is not None else record.outputs,
            "error": error,
            "finished_at": finished_at,
        }
    )
    get_store().put(COLLECTION, run_id, updated.model_dump(mode="json"))
    return updated


def update_node_state(
    run_id: str,
    node_id: str,
    status: NodeStatus,
    output: Any = None,
    error: str | None = None,
    duration_ms: int | None = None,
) -> None:
    record = get_run_record(run_id)
    if record is None:
        return
    states = dict(record.node_states)
    states[node_id] = NodeRunState(
        status=status,
        output=output,
        error=error,
        duration_ms=duration_ms,
        updated_at=datetime.now(UTC),
    )
    updated = record.model_copy(update={"node_states": states})
    get_store().put(COLLECTION, run_id, updated.model_dump(mode="json"))
