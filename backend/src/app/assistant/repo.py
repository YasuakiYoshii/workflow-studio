from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.assistant.schema import ThreadRecord
from app.shared.store import get_store

COLLECTION = "threads"


def _thread_id(workflow_id: str) -> str:
    return f"thread_{workflow_id}"


def get_thread(workflow_id: str) -> ThreadRecord:
    tid = _thread_id(workflow_id)
    doc = get_store().get(COLLECTION, tid)
    if doc is None:
        return ThreadRecord(id=tid, workflow_id=workflow_id, messages=[])
    return ThreadRecord.model_validate(doc)


def save_thread(workflow_id: str, messages: list[dict[str, Any]]) -> ThreadRecord:
    tid = _thread_id(workflow_id)
    record = ThreadRecord(
        id=tid,
        workflow_id=workflow_id,
        messages=messages,
        updated_at=datetime.now(UTC),
    )
    get_store().put(COLLECTION, tid, record.model_dump(mode="json"))
    return record


def clear_thread(workflow_id: str) -> bool:
    return get_store().delete(COLLECTION, _thread_id(workflow_id))
