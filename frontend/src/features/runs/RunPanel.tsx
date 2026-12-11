import {
  createRunApiRunsPost,
  getRunApiRunsRunIdGet,
  listRunsApiRunsGet,
} from '@/shared/api/gen/sdk.gen';
import type { NodeRunState, RunRecord, WorkflowRecord } from '@/shared/api/gen/types.gen';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState } from 'react';

type NodeStatus = NonNullable<NodeRunState['status']>;

type RunPanelProps = {
  workflow: WorkflowRecord;
  onNodeStatusChange: (statuses: Record<string, NodeStatus>) => void;
  onRunErrorChange?: (error: string | null) => void;
};

function formatShortTime(iso: string | undefined): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function RunPanel({ workflow, onNodeStatusChange, onRunErrorChange }: RunPanelProps) {
  const inputId = useId();
  const queryClient = useQueryClient();
  const defaultInputs = Object.fromEntries(
    Object.entries(workflow.spec.inputs ?? {}).map(([k, v]) => [k, v.default ?? '']),
  );
  const [inputsJson, setInputsJson] = useState(JSON.stringify(defaultInputs, null, 2));
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);

  useEffect(() => {
    const nextDefaults = Object.fromEntries(
      Object.entries(workflow.spec.inputs ?? {}).map(([k, v]) => [k, v.default ?? '']),
    );
    setInputsJson(JSON.stringify(nextDefaults, null, 2));
    setSelectedRunId(null);
  }, [workflow.spec.inputs]);

  const runsHistoryQuery = useQuery({
    queryKey: ['runs', workflow.id],
    queryFn: async () => {
      const { data, error } = await listRunsApiRunsGet({
        query: { workflow_id: workflow.id, limit: 20 },
      });
      if (error || !data) return [] as RunRecord[];
      return data;
    },
    refetchInterval: 4000,
  });

  const runMutation = useMutation({
    mutationFn: async (parsedInputs: Record<string, unknown>) => {
      const { data, error } = await createRunApiRunsPost({
        body: {
          workflow_id: workflow.id,
          inputs: parsedInputs,
          wait: false,
        },
      });
      if (error || !data) throw new Error('Failed to start run');
      return data;
    },
    onSuccess: (run) => {
      setSelectedRunId(run.id);
      void queryClient.invalidateQueries({ queryKey: ['runs', workflow.id] });
    },
  });

  const runQuery = useQuery({
    queryKey: ['run', selectedRunId],
    enabled: Boolean(selectedRunId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'queued' || status === 'running' ? 800 : false;
    },
    queryFn: async () => {
      if (!selectedRunId) return null;
      const { data, error } = await getRunApiRunsRunIdGet({
        path: { run_id: selectedRunId },
      });
      if (error || !data) throw new Error('Failed to fetch run');
      return data;
    },
  });

  useEffect(() => {
    const states = runQuery.data?.node_states;
    if (!states) return;
    const mapped: Record<string, NodeStatus> = {};
    for (const [nid, state] of Object.entries(states)) {
      mapped[nid] = state.status ?? 'pending';
    }
    onNodeStatusChange(mapped);
    onRunErrorChange?.(runQuery.data?.error ?? null);

    if (runQuery.data?.status === 'succeeded' || runQuery.data?.status === 'failed') {
      void queryClient.invalidateQueries({ queryKey: ['runs', workflow.id] });
    }
  }, [runQuery.data, onNodeStatusChange, onRunErrorChange, queryClient, workflow.id]);

  function handleRun() {
    setParseError(null);
    try {
      const parsed = JSON.parse(inputsJson) as Record<string, unknown>;
      runMutation.mutate(parsed);
    } catch (err) {
      setParseError(err instanceof Error ? err.message : 'Invalid JSON');
    }
  }

  const activeRun = runQuery.data;
  const history = runsHistoryQuery.data ?? [];

  return (
    <section className="panel-section">
      <h2>Async Run &amp; History</h2>
      <label className="field-label" htmlFor={inputId}>
        Inputs (JSON)
      </label>
      <textarea
        id={inputId}
        className="field-textarea"
        rows={3}
        value={inputsJson}
        onChange={(e) => setInputsJson(e.target.value)}
      />
      {parseError && (
        <p role="alert" style={{ margin: 0, fontSize: '0.8rem', color: 'var(--status-err)' }}>
          {parseError}
        </p>
      )}
      <button
        type="button"
        className="btn btn-primary"
        disabled={runMutation.isPending}
        onClick={handleRun}
      >
        {runMutation.isPending ? 'Dispatching...' : 'Run Workflow (Async)'}
      </button>

      {history.length > 0 && (
        <div className="run-history-block">
          <div className="field-label">過去の実行 ({history.length}件)</div>
          <ul className="history-list">
            {history.map((run) => (
              <li key={run.id}>
                <button
                  type="button"
                  className="wf-list-btn run-history-btn"
                  aria-current={run.id === selectedRunId ? 'true' : undefined}
                  onClick={() => setSelectedRunId(run.id)}
                >
                  <span className="run-status-dot" data-status={run.status ?? 'queued'} />
                  <span style={{ fontWeight: 600 }}>{run.status}</span>
                  <span className="wf-badge">v{run.workflow_version}</span>
                  <span
                    style={{
                      marginInlineStart: 'auto',
                      fontSize: '0.72rem',
                      color: 'var(--text-muted)',
                    }}
                  >
                    {formatShortTime(run.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div aria-live="polite">
        {activeRun && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            <div style={{ fontSize: '0.8rem' }}>
              <strong>Selected Run:</strong> {activeRun.status} · v{activeRun.workflow_version} (
              <code>{activeRun.id}</code>)
            </div>
            {activeRun.error && (
              <pre className="code-block" style={{ color: 'var(--status-err)' }}>
                {activeRun.error}
              </pre>
            )}
            {activeRun.outputs && (
              <pre className="code-block">{JSON.stringify(activeRun.outputs, null, 2)}</pre>
            )}
            {activeRun.node_states && Object.keys(activeRun.node_states).length > 0 && (
              <details className="tool-yaml-details">
                <summary>ノード別実行ログ</summary>
                <pre className="code-block" style={{ maxBlockSize: '180px', overflowY: 'auto' }}>
                  {JSON.stringify(activeRun.node_states, null, 2)}
                </pre>
              </details>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
