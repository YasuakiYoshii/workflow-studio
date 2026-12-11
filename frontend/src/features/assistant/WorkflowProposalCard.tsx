import { saveWorkflowApiWorkflowsPost } from '@/shared/api/gen/sdk.gen';
import type { WorkflowRecord, WorkflowSpec } from '@/shared/api/gen/types.gen';
import type { ToolCallMessagePartProps } from '@assistant-ui/react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

type ProposalResult = {
  valid?: boolean;
  target_workflow_id?: string | null;
  summary?: string;
  node_count?: number;
  spec?: WorkflowSpec;
  yaml_text?: string;
};

type ProposalCardContext = {
  currentWorkflow: WorkflowRecord | null;
  onWorkflowApplied: (workflowId: string) => void;
};

export function createProposalToolRenderer(ctx: ProposalCardContext) {
  return function WorkflowProposalCard({ result, status }: ToolCallMessagePartProps) {
    const queryClient = useQueryClient();
    const [appliedId, setAppliedId] = useState<string | null>(null);
    const [previousSpec, setPreviousSpec] = useState<WorkflowSpec | null>(null);
    const [feedback, setFeedback] = useState<string | null>(null);

    const proposal = (result ?? null) as ProposalResult | null;

    const applyMutation = useMutation({
      mutationFn: async (mode: 'update' | 'new') => {
        if (!proposal?.spec) throw new Error('提案スキーマがありません');
        const targetId = mode === 'update' ? (ctx.currentWorkflow?.id ?? null) : null;
        if (mode === 'update' && ctx.currentWorkflow) {
          setPreviousSpec(ctx.currentWorkflow.spec);
        }
        const { data, error } = await saveWorkflowApiWorkflowsPost({
          body: {
            id: targetId,
            spec: proposal.spec,
            note: mode === 'update' ? 'AIチャット提案を適用' : 'AIチャット提案を新規保存',
          },
        });
        if (error || !data) throw new Error('ワークフローの保存に失敗しました');
        return data;
      },
      onSuccess: (saved) => {
        setAppliedId(saved.id);
        setFeedback(`適用しました (v${saved.version})`);
        void queryClient.invalidateQueries({ queryKey: ['workflows'] });
        void queryClient.invalidateQueries({ queryKey: ['workflow', saved.id] });
        void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', saved.id] });
        void queryClient.invalidateQueries({ queryKey: ['workflow-versions', saved.id] });
        ctx.onWorkflowApplied(saved.id);
      },
      onError: (err) => {
        setFeedback(err instanceof Error ? err.message : '適用に失敗しました');
      },
    });

    const undoMutation = useMutation({
      mutationFn: async () => {
        if (!previousSpec || !appliedId) throw new Error('元に戻すスナップショットがありません');
        const { data, error } = await saveWorkflowApiWorkflowsPost({
          body: {
            id: appliedId,
            spec: previousSpec,
            note: 'チャット提案適用を元に戻す (Undo)',
          },
        });
        if (error || !data) throw new Error('Undo に失敗しました');
        return data;
      },
      onSuccess: (restored) => {
        setAppliedId(null);
        setPreviousSpec(null);
        setFeedback(`元に戻しました (v${restored.version})`);
        void queryClient.invalidateQueries({ queryKey: ['workflows'] });
        void queryClient.invalidateQueries({ queryKey: ['workflow', restored.id] });
        void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', restored.id] });
        void queryClient.invalidateQueries({ queryKey: ['workflow-versions', restored.id] });
        ctx.onWorkflowApplied(restored.id);
      },
    });

    if (status.type === 'running' || !proposal?.spec) {
      return (
        <div className="tool-card">
          <div className="tool-card-header">
            <span className="wf-badge">propose_workflow_spec</span>
            <span className="wf-badge">検証中...</span>
          </div>
          <p className="tool-card-meta">Pydantic + DAG バリデーションを実行しています...</p>
        </div>
      );
    }

    const nodes = proposal.spec.nodes ?? [];

    return (
      <div className="tool-card tool-card-proposal">
        <div className="tool-card-header">
          <strong>{proposal.summary || proposal.spec.name}</strong>
          <span className="wf-badge" style={{ color: 'var(--status-ok)' }}>
            DAG 検証済
          </span>
        </div>

        <div className="tool-node-chips">
          {nodes.map((node) => (
            <span key={node.id} className="wf-badge">
              {node.type}: {node.label || node.id}
            </span>
          ))}
        </div>

        {proposal.yaml_text && (
          <details className="tool-yaml-details">
            <summary>YAML プレビュー ({nodes.length} nodes)</summary>
            <pre className="code-block" style={{ maxBlockSize: '180px', overflowY: 'auto' }}>
              {proposal.yaml_text}
            </pre>
          </details>
        )}

        <div className="tool-card-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={applyMutation.isPending}
            onClick={() => applyMutation.mutate('update')}
          >
            {applyMutation.isPending ? '適用中...' : 'キャンバスに適用'}
          </button>
          <button
            type="button"
            className="btn"
            disabled={applyMutation.isPending}
            onClick={() => applyMutation.mutate('new')}
          >
            新規保存
          </button>
          {appliedId && previousSpec && (
            <button
              type="button"
              className="btn"
              disabled={undoMutation.isPending}
              onClick={() => undoMutation.mutate()}
            >
              元に戻す (Undo)
            </button>
          )}
        </div>

        {feedback && (
          <p className="tool-card-meta" aria-live="polite">
            {feedback}
          </p>
        )}
      </div>
    );
  };
}

export function GenericToolCard({ toolName, result, status }: ToolCallMessagePartProps) {
  return (
    <div className="tool-card">
      <div className="tool-card-header">
        <span className="wf-badge">{toolName}</span>
        <span className="wf-badge">{status.type === 'running' ? '実行中...' : '完了'}</span>
      </div>
      {result !== undefined && (
        <details className="tool-yaml-details">
          <summary>ツール結果を見る</summary>
          <pre className="code-block" style={{ maxBlockSize: '140px', overflowY: 'auto' }}>
            {JSON.stringify(result, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}
