import { AssistantPanel } from '@/features/assistant/AssistantPanel';
import { FlowCanvas } from '@/features/canvas/FlowCanvas';
import { NodeEditorPanel } from '@/features/canvas/NodeEditorPanel';
import { type LiveNodeStatus, useCanvasStore } from '@/features/canvas/store';
import { RunPanel } from '@/features/runs/RunPanel';
import { WorkflowSidebar } from '@/features/workflows/WorkflowSidebar';
import {
  getWorkflowApiWorkflowsWorkflowIdGet,
  listWorkflowsApiWorkflowsGet,
  renameWorkflowApiWorkflowsWorkflowIdRenamePatch,
  rollbackWorkflowApiWorkflowsWorkflowIdRollbackVersionPost,
} from '@/shared/api/gen/sdk.gen';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useId, useState } from 'react';

export function App() {
  const renameInputId = useId();
  const queryClient = useQueryClient();
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [lastRunError, setLastRunError] = useState<string | null>(null);
  const [draftName, setDraftName] = useState('');
  const setNodeStatuses = useCanvasStore((s) => s.setNodeStatuses);
  const resetStatuses = useCanvasStore((s) => s.resetStatuses);
  const selectedNodeId = useCanvasStore((s) => s.selectedNodeId);
  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);

  const workflowsListQuery = useQuery({
    queryKey: ['workflows'],
    queryFn: async () => {
      const { data, error } = await listWorkflowsApiWorkflowsGet();
      if (error || !data) throw new Error('Failed to load workflows');
      return data;
    },
  });

  useEffect(() => {
    if (!selectedWorkflowId && workflowsListQuery.data && workflowsListQuery.data.length > 0) {
      setSelectedWorkflowId(workflowsListQuery.data[0].id);
    }
  }, [selectedWorkflowId, workflowsListQuery.data]);

  const workflowDetailQuery = useQuery({
    queryKey: ['workflow', selectedWorkflowId],
    enabled: Boolean(selectedWorkflowId),
    queryFn: async () => {
      if (!selectedWorkflowId) return null;
      const { data, error } = await getWorkflowApiWorkflowsWorkflowIdGet({
        path: { workflow_id: selectedWorkflowId },
      });
      if (error || !data) throw new Error('Failed to fetch workflow');
      return data;
    },
  });

  const activeWorkflow = workflowDetailQuery.data;

  useEffect(() => {
    if (activeWorkflow) {
      setDraftName(activeWorkflow.spec.name);
    }
  }, [activeWorkflow]);

  const renameMutation = useMutation({
    mutationFn: async (nextName: string) => {
      if (!activeWorkflow) throw new Error('No active workflow');
      const { data, error } = await renameWorkflowApiWorkflowsWorkflowIdRenamePatch({
        path: { workflow_id: activeWorkflow.id },
        body: { name: nextName },
      });
      if (error || !data) throw new Error('名前の保存に失敗しました');
      return data;
    },
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      void queryClient.invalidateQueries({ queryKey: ['workflow', updated.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', updated.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-versions', updated.id] });
    },
  });

  const quickUndoMutation = useMutation({
    mutationFn: async () => {
      if (!activeWorkflow || (activeWorkflow.version ?? 1) <= 1) {
        throw new Error('戻せるバージョンがありません');
      }
      const prevVersion = (activeWorkflow.version ?? 1) - 1;
      const { data, error } = await rollbackWorkflowApiWorkflowsWorkflowIdRollbackVersionPost({
        path: { workflow_id: activeWorkflow.id, version: prevVersion },
      });
      if (error || !data) throw new Error('Undo に失敗しました');
      return data;
    },
    onSuccess: (restored) => {
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      void queryClient.invalidateQueries({ queryKey: ['workflow', restored.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', restored.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-versions', restored.id] });
    },
  });

  const handleSelectWorkflow = useCallback(
    (id: string) => {
      resetStatuses();
      setLastRunError(null);
      setSelectedWorkflowId(id);
    },
    [resetStatuses],
  );

  const handleNodeStatusChange = useCallback(
    (statuses: Record<string, LiveNodeStatus>) => {
      setNodeStatuses(statuses);
    },
    [setNodeStatuses],
  );

  function handleRenameSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!activeWorkflow || !draftName.trim() || draftName.trim() === activeWorkflow.spec.name) {
      return;
    }
    renameMutation.mutate(draftName.trim());
  }

  const selectedNode = activeWorkflow?.spec.nodes.find((n) => n.id === selectedNodeId);
  const currentVersion = activeWorkflow?.version ?? 1;
  const isNameDirty = Boolean(
    activeWorkflow && draftName.trim() && draftName.trim() !== activeWorkflow.spec.name,
  );

  return (
    <div className="studio-shell">
      <header className="studio-header">
        <div className="header-left">
          <h1>Workflow Studio</h1>
          {activeWorkflow && (
            <form onSubmit={handleRenameSubmit} className="header-rename-form">
              <label className="visually-hidden" htmlFor={renameInputId}>
                ワークフロー名
              </label>
              <input
                id={renameInputId}
                type="text"
                className="field-input header-name-input"
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
              />
              <button
                type="submit"
                className="btn btn-sm"
                disabled={!isNameDirty || renameMutation.isPending}
              >
                {renameMutation.isPending ? '保存中...' : '名前保存'}
              </button>
              <span className="wf-badge">v{currentVersion}</span>
              <button
                type="button"
                className="btn btn-sm"
                disabled={currentVersion <= 1 || quickUndoMutation.isPending}
                onClick={() => quickUndoMutation.mutate()}
              >
                Undo (v{Math.max(1, currentVersion - 1)}へ)
              </button>
            </form>
          )}
        </div>

        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
          MCP: <code>/mcp</code>
        </div>
      </header>

      <WorkflowSidebar
        selectedWorkflowId={selectedWorkflowId}
        currentVersion={activeWorkflow?.version ?? null}
        onSelectWorkflow={handleSelectWorkflow}
      />

      <main className="studio-canvas">
        {activeWorkflow ? (
          <FlowCanvas workflow={activeWorkflow} />
        ) : (
          <div style={{ padding: '2rem', color: 'var(--text-muted)' }}>
            ワークフローを読み込み中...
          </div>
        )}
      </main>

      <aside className="studio-inspector" aria-label="Inspector and Assistant">
        {activeWorkflow && selectedNode && (
          <NodeEditorPanel
            workflow={activeWorkflow}
            node={selectedNode}
            onNodeDeleted={() => setSelectedNodeId(null)}
          />
        )}

        <AssistantPanel
          currentWorkflow={activeWorkflow ?? null}
          selectedNodeId={selectedNodeId}
          lastRunError={lastRunError}
          onWorkflowSaved={handleSelectWorkflow}
        />

        {activeWorkflow && (
          <RunPanel
            workflow={activeWorkflow}
            onNodeStatusChange={handleNodeStatusChange}
            onRunErrorChange={setLastRunError}
          />
        )}
      </aside>
    </div>
  );
}
