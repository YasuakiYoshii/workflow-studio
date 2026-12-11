import '@xyflow/react/dist/style.css';
import { WorkflowNodeCard } from '@/features/canvas/WorkflowNodeCard';
import {
  type NodeKind,
  addEdgeToSpec,
  createDefaultNode,
  removeEdgesFromSpec,
  removeNodeFromSpec,
  updateEdgeConditionInSpec,
  upsertNodeInSpec,
} from '@/features/canvas/nodeTemplates';
import { useCanvasStore } from '@/features/canvas/store';
import {
  saveWorkflowApiWorkflowsPost,
  updateLayoutApiWorkflowsWorkflowIdLayoutPatch,
} from '@/shared/api/gen/sdk.gen';
import type { NodePosition, WorkflowRecord, WorkflowSpec } from '@/shared/api/gen/types.gen';
import { type StudioFlowNode, buildAutoLayout } from '@/shared/lib/layout';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Background,
  type Connection,
  Controls,
  type Edge,
  MiniMap,
  type NodeTypes,
  Panel,
  ReactFlow,
  useEdgesState,
  useNodesState,
} from '@xyflow/react';
import { useEffect, useState } from 'react';

const nodeTypes: NodeTypes = {
  workflowNode: WorkflowNodeCard,
};

type FlowCanvasProps = {
  workflow: WorkflowRecord;
};

type SaveSpecPayload = {
  spec: WorkflowSpec;
  uiLayout?: Record<string, NodePosition>;
  note: string;
  selectNodeId?: string | null;
};

function extractApiError(error: unknown): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    const detail = (error as { detail: unknown }).detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string };
      if (first?.msg) return first.msg;
    }
  }
  return '保存に失敗しました（循環参照または不正なグラフ構造の可能性があります）';
}

export function FlowCanvas({ workflow }: FlowCanvasProps) {
  const queryClient = useQueryClient();
  const initial = buildAutoLayout(workflow);
  const [nodes, setNodes, onNodesChange] = useNodesState<StudioFlowNode>(initial.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(initial.edges);
  const [canvasError, setCanvasError] = useState<string | null>(null);

  const setSelectedNodeId = useCanvasStore((s) => s.setSelectedNodeId);
  const selectedEdge = useCanvasStore((s) => s.selectedEdge);
  const setSelectedEdge = useCanvasStore((s) => s.setSelectedEdge);

  useEffect(() => {
    const next = buildAutoLayout(workflow);
    setNodes(next.nodes);
    setEdges(next.edges);
  }, [workflow, setNodes, setEdges]);

  const saveSpecMutation = useMutation({
    mutationFn: async (payload: SaveSpecPayload) => {
      const { data, error } = await saveWorkflowApiWorkflowsPost({
        body: {
          id: workflow.id,
          spec: payload.spec,
          ui_layout: payload.uiLayout,
          note: payload.note,
        },
      });
      if (error || !data) {
        throw new Error(extractApiError(error));
      }
      return { saved: data, selectNodeId: payload.selectNodeId };
    },
    onSuccess: ({ saved, selectNodeId }) => {
      setCanvasError(null);
      if (selectNodeId !== undefined) {
        setSelectedNodeId(selectNodeId);
      }
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      void queryClient.invalidateQueries({ queryKey: ['workflow', saved.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', saved.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-versions', saved.id] });
    },
    onError: (err) => {
      setCanvasError(err instanceof Error ? err.message : 'グラフの保存に失敗しました');
      // Restore canvas to last valid server state
      const restored = buildAutoLayout(workflow);
      setNodes(restored.nodes);
      setEdges(restored.edges);
    },
  });

  function collectLayoutMap(targetNodes: StudioFlowNode[]): Record<string, NodePosition> {
    const layout: Record<string, NodePosition> = {};
    for (const node of targetNodes) {
      layout[node.id] = { x: Math.round(node.position.x), y: Math.round(node.position.y) };
    }
    return layout;
  }

  async function saveCurrentLayout(targetNodes: StudioFlowNode[]) {
    await updateLayoutApiWorkflowsWorkflowIdLayoutPatch({
      path: { workflow_id: workflow.id },
      body: collectLayoutMap(targetNodes),
    });
  }

  function handleAutoArrange() {
    const arranged = buildAutoLayout(workflow, true);
    setNodes(arranged.nodes);
    setEdges(arranged.edges);
    void saveCurrentLayout(arranged.nodes);
  }

  function handleAddNode(kind: NodeKind) {
    setCanvasError(null);
    const existingIds = new Set(workflow.spec.nodes.map((n) => n.id));
    const created = createDefaultNode(kind, existingIds);
    const nextSpec = upsertNodeInSpec(workflow.spec, created);

    const currentLayout = collectLayoutMap(nodes);
    const maxX = nodes.reduce((acc, n) => Math.max(acc, n.position.x), 40);
    const avgY =
      nodes.length > 0
        ? Math.round(nodes.reduce((acc, n) => acc + n.position.y, 0) / nodes.length)
        : 140;
    currentLayout[created.id] = { x: Math.round(maxX + 290), y: avgY };

    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: currentLayout,
      note: `ノード追加: ${created.id} (${kind})`,
      selectNodeId: created.id,
    });
  }

  function handleConnect(connection: Connection) {
    if (!connection.source || !connection.target) return;
    setCanvasError(null);
    const { nextSpec, added } = addEdgeToSpec(workflow.spec, connection.source, connection.target);
    if (!added) return;
    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: collectLayoutMap(nodes),
      note: `エッジ接続: ${connection.source} -> ${connection.target}`,
    });
  }

  function handleEdgesDelete(deletedEdges: Edge[]) {
    if (deletedEdges.length === 0) return;
    setCanvasError(null);
    const nextSpec = removeEdgesFromSpec(
      workflow.spec,
      deletedEdges.map((e) => ({ source: e.source, target: e.target })),
    );
    setSelectedEdge(null);
    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: collectLayoutMap(nodes),
      note: `エッジ削除 (${deletedEdges.length}本)`,
    });
  }

  function handleNodesDelete(deletedNodes: StudioFlowNode[]) {
    if (deletedNodes.length === 0) return;
    if (workflow.spec.nodes.length - deletedNodes.length < 1) {
      setCanvasError('ワークフローには最低1つのノードが必要です');
      const restored = buildAutoLayout(workflow);
      setNodes(restored.nodes);
      setEdges(restored.edges);
      return;
    }
    setCanvasError(null);
    let nextSpec = workflow.spec;
    for (const node of deletedNodes) {
      nextSpec = removeNodeFromSpec(nextSpec, node.id);
    }
    const nextLayout = collectLayoutMap(nodes);
    for (const node of deletedNodes) {
      delete nextLayout[node.id];
    }
    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: nextLayout,
      note: `ノード削除: ${deletedNodes.map((n) => n.id).join(', ')}`,
      selectNodeId: null,
    });
  }

  const activeEdgeRecord = selectedEdge
    ? (workflow.spec.edges ?? []).find(
        (e) => e.source === selectedEdge.source && e.target === selectedEdge.target,
      )
    : undefined;
  const activeEdgeSourceNode = activeEdgeRecord
    ? workflow.spec.nodes.find((n) => n.id === activeEdgeRecord.source)
    : undefined;

  function handleUpdateSelectedEdgeCondition(conditionValue: string) {
    if (!activeEdgeRecord) return;
    const nextCondition = conditionValue === '' ? null : conditionValue;
    const nextSpec = updateEdgeConditionInSpec(
      workflow.spec,
      activeEdgeRecord.source,
      activeEdgeRecord.target,
      nextCondition,
    );
    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: collectLayoutMap(nodes),
      note: `分岐条件更新: ${activeEdgeRecord.source} -> ${activeEdgeRecord.target}`,
    });
  }

  function handleDeleteSelectedEdge() {
    if (!activeEdgeRecord) return;
    const nextSpec = removeEdgesFromSpec(workflow.spec, [
      { source: activeEdgeRecord.source, target: activeEdgeRecord.target },
    ]);
    setSelectedEdge(null);
    saveSpecMutation.mutate({
      spec: nextSpec,
      uiLayout: collectLayoutMap(nodes),
      note: `エッジ削除: ${activeEdgeRecord.source} -> ${activeEdgeRecord.target}`,
    });
  }

  return (
    <div style={{ inlineSize: '100%', blockSize: '100%' }}>
      <ReactFlow
        colorMode="system"
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={handleConnect}
        onNodesDelete={handleNodesDelete}
        onEdgesDelete={handleEdgesDelete}
        onNodeClick={(_, node) => setSelectedNodeId(node.id)}
        onEdgeClick={(_, edge) => setSelectedEdge({ source: edge.source, target: edge.target })}
        onPaneClick={() => {
          setSelectedNodeId(null);
          setSelectedEdge(null);
        }}
        onNodeDragStop={() => void saveCurrentLayout(nodes)}
        fitView
      >
        <Background gap={18} size={1} color="var(--border-subtle)" />
        <Controls />
        <MiniMap
          zoomable
          pannable
          nodeColor="var(--accent)"
          nodeStrokeColor="var(--text-primary)"
          maskColor="color-mix(in srgb, var(--surface-bg) 72%, transparent)"
          style={{
            backgroundColor: 'var(--surface-panel)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 8,
          }}
        />

        <Panel position="top-left">
          <div className="canvas-toolbar" role="toolbar" aria-label="Add workflow nodes">
            <span className="canvas-toolbar-label">ノード追加:</span>
            <button
              type="button"
              className="btn btn-sm"
              disabled={saveSpecMutation.isPending}
              onClick={() => handleAddNode('http')}
            >
              + HTTP
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={saveSpecMutation.isPending}
              onClick={() => handleAddNode('python')}
            >
              + Python
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={saveSpecMutation.isPending}
              onClick={() => handleAddNode('agent')}
            >
              + AI Agent
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={saveSpecMutation.isPending}
              onClick={() => handleAddNode('condition')}
            >
              + Condition
            </button>
          </div>
        </Panel>

        <Panel position="top-right">
          <button type="button" className="btn btn-sm" onClick={handleAutoArrange}>
            Auto Layout (dagre)
          </button>
        </Panel>

        {activeEdgeRecord && (
          <Panel position="bottom-center">
            <div className="canvas-edge-bar">
              <span>
                Edge: <code>{activeEdgeRecord.source}</code> →{' '}
                <code>{activeEdgeRecord.target}</code>
              </span>
              {activeEdgeSourceNode?.type === 'condition' && (
                <select
                  aria-label="分岐条件"
                  className="field-input"
                  style={{ inlineSize: 'auto', paddingBlock: '0.2rem' }}
                  value={activeEdgeRecord.condition ?? ''}
                  onChange={(e) => handleUpdateSelectedEdgeCondition(e.target.value)}
                >
                  <option value="true">true</option>
                  <option value="false">false</option>
                  <option value="">条件なし</option>
                </select>
              )}
              <button
                type="button"
                className="btn btn-sm btn-danger"
                disabled={saveSpecMutation.isPending}
                onClick={handleDeleteSelectedEdge}
              >
                エッジ削除
              </button>
            </div>
          </Panel>
        )}

        {canvasError && (
          <Panel position="bottom-left">
            <div className="canvas-error-banner" role="alert">
              <span>{canvasError}</span>
              <button type="button" className="btn btn-sm" onClick={() => setCanvasError(null)}>
                閉じる
              </button>
            </div>
          </Panel>
        )}
      </ReactFlow>
    </div>
  );
}
