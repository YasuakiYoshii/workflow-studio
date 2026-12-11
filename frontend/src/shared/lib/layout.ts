import type { NodePosition, WorkflowRecord } from '@/shared/api/gen/types.gen';
import dagre from '@dagrejs/dagre';
import type { Edge, Node } from '@xyflow/react';

export type WorkflowNodeData = {
  nodeId: string;
  label: string;
  nodeType: string;
  subtitle: string;
};

export type StudioFlowNode = Node<WorkflowNodeData, 'workflowNode'>;

const NODE_WIDTH = 230;
const NODE_HEIGHT = 84;

function summarizeNode(node: WorkflowRecord['spec']['nodes'][number]): string {
  switch (node.type) {
    case 'http':
      return `${node.method ?? 'GET'} ${node.url}`;
    case 'python':
      return `Python (${node.timeout_sec ?? 30}s sandbox)`;
    case 'agent':
      return `Model: ${node.model ?? 'claude-sonnet-5-5'}`;
    case 'condition':
      return node.expression;
    default:
      return '';
  }
}

export function buildAutoLayout(
  record: WorkflowRecord,
  ignoreSavedLayout = false,
): { nodes: StudioFlowNode[]; edges: Edge[] } {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', ranksep: 80, nodesep: 48 });

  for (const node of record.spec.nodes) {
    g.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  for (const edge of record.spec.edges ?? []) {
    g.setEdge(edge.source, edge.target);
  }
  dagre.layout(g);

  const savedLayout: Record<string, NodePosition> = ignoreSavedLayout
    ? {}
    : (record.ui_layout ?? {});

  const nodes: StudioFlowNode[] = record.spec.nodes.map((node) => {
    const saved = savedLayout[node.id];
    const computed = g.node(node.id) as { x: number; y: number } | undefined;
    const position = saved
      ? { x: saved.x, y: saved.y }
      : {
          x: Math.round((computed?.x ?? 100) - NODE_WIDTH / 2),
          y: Math.round((computed?.y ?? 100) - NODE_HEIGHT / 2),
        };

    return {
      id: node.id,
      type: 'workflowNode',
      position,
      data: {
        nodeId: node.id,
        label: node.label || node.id,
        nodeType: node.type ?? 'node',
        subtitle: summarizeNode(node),
      },
    };
  });

  const edges: Edge[] = (record.spec.edges ?? []).map((edge, idx) => ({
    id: `${edge.source}-${edge.target}-${idx}`,
    source: edge.source,
    target: edge.target,
    label: edge.condition ?? undefined,
    animated: false,
  }));

  return { nodes, edges };
}
