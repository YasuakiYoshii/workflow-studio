import {
  exportWorkflowYamlApiWorkflowsWorkflowIdYamlGet,
  listWorkflowVersionsApiWorkflowsWorkflowIdVersionsGet,
  listWorkflowsApiWorkflowsGet,
  rollbackWorkflowApiWorkflowsWorkflowIdRollbackVersionPost,
  saveWorkflowApiWorkflowsPost,
} from '@/shared/api/gen/sdk.gen';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';

type WorkflowSidebarProps = {
  selectedWorkflowId: string | null;
  currentVersion: number | null;
  onSelectWorkflow: (id: string) => void;
};

export function WorkflowSidebar({
  selectedWorkflowId,
  currentVersion,
  onSelectWorkflow,
}: WorkflowSidebarProps) {
  const newNameId = useId();
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');

  const workflowsQuery = useQuery({
    queryKey: ['workflows'],
    queryFn: async () => {
      const { data, error } = await listWorkflowsApiWorkflowsGet();
      if (error || !data) throw new Error('Failed to load workflows');
      return data;
    },
  });

  const versionsQuery = useQuery({
    queryKey: ['workflow-versions', selectedWorkflowId],
    enabled: Boolean(selectedWorkflowId),
    queryFn: async () => {
      if (!selectedWorkflowId) return [];
      const { data, error } = await listWorkflowVersionsApiWorkflowsWorkflowIdVersionsGet({
        path: { workflow_id: selectedWorkflowId },
      });
      if (error || !data) return [];
      return data;
    },
  });

  const yamlQuery = useQuery({
    queryKey: ['workflow-yaml', selectedWorkflowId],
    enabled: Boolean(selectedWorkflowId),
    queryFn: async () => {
      if (!selectedWorkflowId) return '';
      const { data, error } = await exportWorkflowYamlApiWorkflowsWorkflowIdYamlGet({
        path: { workflow_id: selectedWorkflowId },
        parseAs: 'text',
      });
      if (error) throw new Error('Failed to load YAML');
      return typeof data === 'string' ? data : '';
    },
  });

  const createMutation = useMutation({
    mutationFn: async (name: string) => {
      const { data, error } = await saveWorkflowApiWorkflowsPost({
        body: {
          note: '新規作成',
          spec: {
            name,
            description: '新規作成したワークフロー',
            inputs: {
              input_text: {
                type: 'string',
                required: true,
                default: 'Hello',
                description: '入力テキスト',
              },
            },
            nodes: [
              {
                id: 'step_1',
                type: 'agent',
                label: 'AIエージェント',
                model: 'claude-sonnet-5-5',
                user_prompt: '次を処理してください: {{ inputs.input_text }}',
              },
            ],
            edges: [],
            outputs: { result: '{{ nodes.step_1.output.text }}' },
          },
        },
      });
      if (error || !data) throw new Error('新規ワークフロー作成に失敗しました');
      return data;
    },
    onSuccess: (created) => {
      setNewName('');
      setCreating(false);
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      onSelectWorkflow(created.id);
    },
  });

  const rollbackMutation = useMutation({
    mutationFn: async (targetVersion: number) => {
      if (!selectedWorkflowId) throw new Error('Workflow not selected');
      const { data, error } = await rollbackWorkflowApiWorkflowsWorkflowIdRollbackVersionPost({
        path: { workflow_id: selectedWorkflowId, version: targetVersion },
      });
      if (error || !data) throw new Error('ロールバックに失敗しました');
      return data;
    },
    onSuccess: (restored) => {
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      void queryClient.invalidateQueries({ queryKey: ['workflow', restored.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', restored.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-versions', restored.id] });
    },
  });

  function handleCreateSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!newName.trim()) return;
    createMutation.mutate(newName.trim());
  }

  return (
    <nav className="studio-sidebar" aria-label="Workflows">
      <div className="panel-section">
        <div className="chat-header-row">
          <h2>Workflows</h2>
          <button type="button" className="btn btn-sm" onClick={() => setCreating((prev) => !prev)}>
            {creating ? '閉じる' : '+ 新規'}
          </button>
        </div>

        {creating && (
          <form onSubmit={handleCreateSubmit} className="inline-form-col">
            <label className="field-label" htmlFor={newNameId}>
              ワークフロー名
            </label>
            <input
              id={newNameId}
              className="field-input"
              type="text"
              placeholder="例: 朝のニュース要約"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              required
            />
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={createMutation.isPending || !newName.trim()}
            >
              {createMutation.isPending ? '作成中...' : '作成する'}
            </button>
          </form>
        )}

        {workflowsQuery.isLoading && <p style={{ margin: 0, fontSize: '0.85rem' }}>Loading...</p>}
        <ul className="wf-list">
          {(workflowsQuery.data ?? []).map((wf) => (
            <li key={wf.id}>
              <button
                type="button"
                className="wf-list-btn"
                aria-current={wf.id === selectedWorkflowId ? 'true' : undefined}
                onClick={() => onSelectWorkflow(wf.id)}
              >
                <div>{wf.name}</div>
                <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                  v{wf.version} · {wf.node_count} nodes
                </div>
              </button>
            </li>
          ))}
        </ul>
      </div>

      {selectedWorkflowId && (
        <div className="panel-section">
          <h2>Version History</h2>
          <ul className="history-list">
            {(versionsQuery.data ?? []).map((ver) => {
              const isCurrent = ver.version === currentVersion;
              return (
                <li key={ver.version} className="history-item">
                  <div className="history-item-top">
                    <strong>v{ver.version}</strong>
                    <span className="wf-badge">{ver.node_count} nodes</span>
                  </div>
                  <div className="history-item-meta">{ver.note || ver.name}</div>
                  {!isCurrent && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={rollbackMutation.isPending}
                      onClick={() => rollbackMutation.mutate(ver.version)}
                    >
                      v{ver.version} へ復元
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {selectedWorkflowId && (
        <details className="panel-section" open>
          <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: '0.88rem' }}>
            YAML Definition
          </summary>
          <pre
            className="code-block"
            style={{ maxBlockSize: '30dvb', overflowY: 'auto', marginBlockStart: '0.5rem' }}
          >
            {yamlQuery.data || '# loading...'}
          </pre>
        </details>
      )}
    </nav>
  );
}
