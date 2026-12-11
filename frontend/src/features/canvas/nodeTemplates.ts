import type {
  AgentNode,
  ConditionNode,
  HttpNode,
  PythonNode,
  WorkflowEdge,
  WorkflowSpec,
} from '@/shared/api/gen/types.gen';

export const AGENT_MODEL_OPTIONS = [
  { value: 'claude-haiku-5-5', label: 'Claude Haiku 5.5（高速・低コスト）' },
  { value: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5（バランス・標準）' },
  { value: 'claude-opus-5-5', label: 'Claude Opus 5.5（最高性能・複雑推論）' },
  { value: 'claude-sonnet-5', label: 'Claude Sonnet 5' },
  { value: 'claude-opus-5', label: 'Claude Opus 5' },
  { value: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6' },
  { value: 'claude-haiku-4-5-20251001', label: 'Claude Haiku 4.5 (Legacy)' },
] as const;

export const DEFAULT_AGENT_MODEL = 'claude-sonnet-5-5';

export type NodeKind = 'http' | 'python' | 'agent' | 'condition';
export type AnyWorkflowNode = AgentNode | PythonNode | HttpNode | ConditionNode;

export function generateUniqueNodeId(kind: NodeKind, existingIds: Set<string>): string {
  let idx = 1;
  while (existingIds.has(`${kind}_${idx}`)) {
    idx += 1;
  }
  return `${kind}_${idx}`;
}

export function createDefaultNode(kind: NodeKind, existingIds: Set<string>): AnyWorkflowNode {
  const id = generateUniqueNodeId(kind, existingIds);
  switch (kind) {
    case 'http':
      return {
        id,
        type: 'http',
        label: `HTTP API (${id})`,
        method: 'GET',
        url: 'https://jsonplaceholder.typicode.com/posts/1',
        headers: {},
        timeout_sec: 15,
      };
    case 'python':
      return {
        id,
        type: 'python',
        label: `Python (${id})`,
        inputs: {},
        code: '# inputs 辞書を受け取り result に出力を代入してください\nresult = {"ok": True, "inputs": inputs}\n',
        timeout_sec: 20,
      };
    case 'agent':
      return {
        id,
        type: 'agent',
        label: `AI Agent (${id})`,
        model: DEFAULT_AGENT_MODEL,
        system_prompt: '簡潔に日本語で回答してください。',
        user_prompt: '次のデータを処理してください: {{ inputs }}',
        temperature: 0.2,
        tools: [],
        max_steps: 5,
      };
    case 'condition':
      return {
        id,
        type: 'condition',
        label: `Condition (${id})`,
        expression: 'True',
      };
  }
}

export function removeNodeFromSpec(spec: WorkflowSpec, nodeId: string): WorkflowSpec {
  return {
    ...spec,
    nodes: spec.nodes.filter((n) => n.id !== nodeId),
    edges: (spec.edges ?? []).filter((e) => e.source !== nodeId && e.target !== nodeId),
  };
}

export function upsertNodeInSpec(spec: WorkflowSpec, updatedNode: AnyWorkflowNode): WorkflowSpec {
  const exists = spec.nodes.some((n) => n.id === updatedNode.id);
  const nodes = exists
    ? spec.nodes.map((n) => (n.id === updatedNode.id ? updatedNode : n))
    : [...spec.nodes, updatedNode];
  return {
    ...spec,
    nodes,
  };
}

export function addEdgeToSpec(
  spec: WorkflowSpec,
  source: string,
  target: string,
): { nextSpec: WorkflowSpec; added: boolean } {
  const edges = spec.edges ?? [];
  const duplicate = edges.some((e) => e.source === source && e.target === target);
  if (duplicate || source === target) {
    return { nextSpec: spec, added: false };
  }

  const sourceNode = spec.nodes.find((n) => n.id === source);
  let condition: string | null = null;
  if (sourceNode?.type === 'condition') {
    const existingConditions = new Set(
      edges.filter((e) => e.source === source).map((e) => e.condition),
    );
    condition = existingConditions.has('true') ? 'false' : 'true';
  }

  const newEdge: WorkflowEdge = { source, target, condition };
  return {
    nextSpec: {
      ...spec,
      edges: [...edges, newEdge],
    },
    added: true,
  };
}

export function removeEdgesFromSpec(
  spec: WorkflowSpec,
  targets: Array<{ source: string; target: string }>,
): WorkflowSpec {
  const targetSet = new Set(targets.map((t) => `${t.source}::${t.target}`));
  return {
    ...spec,
    edges: (spec.edges ?? []).filter((e) => !targetSet.has(`${e.source}::${e.target}`)),
  };
}

export function updateEdgeConditionInSpec(
  spec: WorkflowSpec,
  source: string,
  target: string,
  condition: string | null,
): WorkflowSpec {
  return {
    ...spec,
    edges: (spec.edges ?? []).map((e) =>
      e.source === source && e.target === target ? { ...e, condition } : e,
    ),
  };
}
