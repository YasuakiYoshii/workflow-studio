"""Public facade for the runs domain module."""

from __future__ import annotations

from typing import Any, Literal, cast

from app.engine import public as engine_public
from app.runs import queue, repo
from app.runs.schema import NodeStatus, RunRecord
from app.shared.telemetry import get_logger, record_workflow_run_metric
from app.workflows import public as workflows_public


async def execute_run_by_id(run_id: str) -> RunRecord:
    run = repo.get_run_record(run_id)
    if run is None:
        raise ValueError(f"Run not found: {run_id}")

    wf = workflows_public.get_workflow(run.workflow_id)
    if wf is None:
        repo.update_run_status(run_id, status="failed", error="Workflow not found")
        updated = repo.get_run_record(run_id)
        assert updated is not None
        return updated

    repo.update_run_status(run_id, status="running")

    async def _on_node_update(
        node_id: str,
        status: str,
        output: Any,
        error: str | None,
        duration_ms: int | None,
    ) -> None:
        repo.update_node_state(
            run_id=run_id,
            node_id=node_id,
            status=cast(NodeStatus, status),
            output=output,
            error=error,
            duration_ms=duration_ms,
        )

    log = get_logger("app.runs")
    try:
        outputs = await engine_public.execute_workflow(
            spec=wf.spec,
            inputs=run.inputs,
            on_node_update=_on_node_update,
        )
        repo.update_run_status(run_id, status="succeeded", outputs=outputs)
        record_workflow_run_metric("succeeded")
        log.info(
            "workflow.run.completed",
            **{
                "app.run.id": run_id,
                "app.workflow.id": wf.id,
                "app.workflow.version": wf.version,
                "status": "succeeded",
            },
        )
    except Exception as exc:
        repo.update_run_status(run_id, status="failed", error=str(exc))
        record_workflow_run_metric("failed")
        log.error(
            "workflow.run.failed",
            **{
                "app.run.id": run_id,
                "app.workflow.id": wf.id,
                "app.workflow.version": wf.version,
                "status": "failed",
                "error.type": type(exc).__name__,
            },
        )

    final_record = repo.get_run_record(run_id)
    assert final_record is not None
    return final_record


async def _run_background_worker(run_id: str) -> None:
    await execute_run_by_id(run_id)


async def create_run(
    workflow_id: str,
    inputs: dict[str, Any],
    wait: bool = False,
) -> RunRecord:
    wf = workflows_public.get_workflow(workflow_id)
    if wf is None:
        raise LookupError(f"Workflow not found: {workflow_id}")

    record = repo.create_run_record(
        workflow_id=wf.id,
        workflow_version=wf.version,
        node_ids=[n.id for n in wf.spec.nodes],
        inputs=inputs,
    )

    if wait:
        return await execute_run_by_id(record.id)

    await queue.enqueue_run(record.id, _run_background_worker)
    return record


def get_run(run_id: str) -> RunRecord | None:
    return repo.get_run_record(run_id)


def list_runs(workflow_id: str | None = None, limit: int = 30) -> list[RunRecord]:
    return repo.list_run_records(workflow_id=workflow_id, limit=limit)


def run_status_summary(run_id: str) -> Literal["queued", "running", "succeeded", "failed"] | None:
    rec = repo.get_run_record(run_id)
    return rec.status if rec else None
