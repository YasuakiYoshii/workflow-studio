from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.shared.store import get_store
from app.workflows.schema import (
    AgentNode,
    HttpNode,
    NodePosition,
    PythonNode,
    WorkflowEdge,
    WorkflowInputDef,
    WorkflowRecord,
    WorkflowSpec,
    WorkflowVersionRecord,
)

COLLECTION = "workflows"
VERSIONS_COLLECTION = "workflow_versions"


def _version_doc_id(workflow_id: str, version: int) -> str:
    return f"{workflow_id}__v{version:06d}"


def _write_version_snapshot(record: WorkflowRecord, note: str = "") -> None:
    snap = WorkflowVersionRecord(
        workflow_id=record.id,
        version=record.version,
        spec=record.spec,
        note=note,
        created_at=record.updated_at,
    )
    get_store().put(
        VERSIONS_COLLECTION,
        _version_doc_id(record.id, record.version),
        snap.model_dump(mode="json"),
    )


def _starter_workflow() -> WorkflowRecord:
    spec = WorkflowSpec(
        name="API取得 → Python整形 → AI要約（サンプル）",
        description="外部APIからJSONを取得し、隔離Pythonで加工してAIエージェントが要約する基本フロー",
        inputs={
            "topic": WorkflowInputDef(
                type="string",
                required=True,
                default="FastAPI Remote MCP",
                description="要約したいトピック",
            )
        },
        nodes=[
            HttpNode(
                id="fetch_sample",
                label="APIデータ取得",
                method="GET",
                url="https://jsonplaceholder.typicode.com/posts/1",
                timeout_sec=10,
            ),
            PythonNode(
                id="transform_data",
                label="Pythonデータ整形",
                inputs={
                    "topic": "{{ inputs.topic }}",
                    "post": "{{ nodes.fetch_sample.output.body }}",
                },
                code=(
                    "post = inputs.get('post') or {}\n"
                    "title = (\n"
                    "    post.get('title', 'No title')\n"
                    "    if isinstance(post, dict)\n"
                    "    else str(post)\n"
                    ")\n"
                    "result = {\n"
                    "    'topic': inputs.get('topic'),\n"
                    "    'title_upper': title.upper(),\n"
                    "    'char_count': len(title),\n"
                    "}\n"
                ),
                timeout_sec=15,
            ),
            AgentNode(
                id="summarize_agent",
                label="AI要約エージェント",
                model="claude-sonnet-5-5",
                system_prompt="技術リサーチャーとして簡潔に日本語でまとめてください。",
                user_prompt=(
                    "トピック: {{ inputs.topic }}\n"
                    "整形データ: {{ nodes.transform_data.output }}"
                ),
            ),
        ],
        edges=[
            WorkflowEdge(source="fetch_sample", target="transform_data"),
            WorkflowEdge(source="transform_data", target="summarize_agent"),
        ],
        outputs={"summary": "{{ nodes.summarize_agent.output.text }}"},
    )
    return WorkflowRecord(
        id="wf_starter_demo",
        spec=spec,
        ui_layout={
            "fetch_sample": NodePosition(x=60, y=140),
            "transform_data": NodePosition(x=370, y=140),
            "summarize_agent": NodePosition(x=680, y=140),
        },
        version=1,
    )


def ensure_seeded() -> None:
    store = get_store()
    if not store.list_all(COLLECTION):
        starter = _starter_workflow()
        store.put(COLLECTION, starter.id, starter.model_dump(mode="json"))
        _write_version_snapshot(starter, note="初期サンプル作成")


def _ensure_snapshot_exists(record: WorkflowRecord) -> None:
    """Backfill snapshot for workflows saved prior to version-history tracking."""
    doc_id = _version_doc_id(record.id, record.version)
    if get_store().get(VERSIONS_COLLECTION, doc_id) is None:
        _write_version_snapshot(record, note="自動スナップショット")


def list_records() -> list[WorkflowRecord]:
    ensure_seeded()
    store = get_store()
    records = [WorkflowRecord.model_validate(doc) for doc in store.list_all(COLLECTION)]
    for rec in records:
        _ensure_snapshot_exists(rec)
    return sorted(records, key=lambda r: r.updated_at, reverse=True)


def get_record(workflow_id: str) -> WorkflowRecord | None:
    ensure_seeded()
    doc = get_store().get(COLLECTION, workflow_id)
    if doc is None:
        return None
    record = WorkflowRecord.model_validate(doc)
    _ensure_snapshot_exists(record)
    return record


def save_record(
    spec: WorkflowSpec,
    workflow_id: str | None = None,
    ui_layout: dict[str, NodePosition] | None = None,
    note: str = "",
) -> WorkflowRecord:
    store = get_store()
    target_id = workflow_id or f"wf_{uuid.uuid4().hex[:10]}"
    existing = get_record(target_id)

    merged_layout = existing.ui_layout if existing else {}
    if ui_layout is not None:
        merged_layout = ui_layout

    record = WorkflowRecord(
        id=target_id,
        spec=spec,
        ui_layout=merged_layout,
        version=(existing.version + 1) if existing else 1,
        updated_at=datetime.now(UTC),
    )
    store.put(COLLECTION, target_id, record.model_dump(mode="json"))
    _write_version_snapshot(record, note=note or ("更新" if existing else "新規作成"))
    return record


def list_versions(workflow_id: str) -> list[WorkflowVersionRecord]:
    ensure_seeded()
    current = get_record(workflow_id)
    if current is not None:
        _ensure_snapshot_exists(current)
    all_docs = get_store().list_all(VERSIONS_COLLECTION)
    versions = [
        WorkflowVersionRecord.model_validate(doc)
        for doc in all_docs
        if doc.get("workflow_id") == workflow_id
    ]
    versions.sort(key=lambda v: v.version, reverse=True)
    return versions


def get_version(workflow_id: str, version: int) -> WorkflowVersionRecord | None:
    doc = get_store().get(VERSIONS_COLLECTION, _version_doc_id(workflow_id, version))
    if doc is None:
        return None
    return WorkflowVersionRecord.model_validate(doc)


def rollback_record(workflow_id: str, target_version: int) -> WorkflowRecord | None:
    snap = get_version(workflow_id, target_version)
    if snap is None:
        return None
    return save_record(
        spec=snap.spec,
        workflow_id=workflow_id,
        note=f"v{target_version} からロールバック",
    )


def rename_record(
    workflow_id: str,
    name: str,
    description: str | None = None,
) -> WorkflowRecord | None:
    existing = get_record(workflow_id)
    if existing is None:
        return None
    updates: dict[str, object] = {"name": name}
    if description is not None:
        updates["description"] = description
    new_spec = existing.spec.model_copy(update=updates)
    return save_record(
        spec=new_spec,
        workflow_id=workflow_id,
        note=f"名前を変更: {name}",
    )


def update_layout(workflow_id: str, ui_layout: dict[str, NodePosition]) -> WorkflowRecord | None:
    existing = get_record(workflow_id)
    if existing is None:
        return None
    updated = existing.model_copy(
        update={"ui_layout": ui_layout, "updated_at": datetime.now(UTC)}
    )
    get_store().put(COLLECTION, workflow_id, updated.model_dump(mode="json"))
    return updated


def delete_record(workflow_id: str) -> bool:
    return get_store().delete(COLLECTION, workflow_id)
