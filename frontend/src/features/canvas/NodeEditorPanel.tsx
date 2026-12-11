import {
  AGENT_MODEL_OPTIONS,
  type AnyWorkflowNode,
  DEFAULT_AGENT_MODEL,
  removeNodeFromSpec,
  updateEdgeConditionInSpec,
  upsertNodeInSpec,
} from '@/features/canvas/nodeTemplates';
import { saveWorkflowApiWorkflowsPost } from '@/shared/api/gen/sdk.gen';
import type {
  AgentNode,
  ConditionNode,
  HttpNode,
  PythonNode,
  WorkflowRecord,
  WorkflowSpec,
} from '@/shared/api/gen/types.gen';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState } from 'react';

type NodeEditorPanelProps = {
  workflow: WorkflowRecord;
  node: AnyWorkflowNode;
  onNodeDeleted: () => void;
};

type SaveArgs = {
  spec: WorkflowSpec;
  note: string;
  deleted?: boolean;
};

export function NodeEditorPanel({ workflow, node, onNodeDeleted }: NodeEditorPanelProps) {
  const baseId = useId();
  const queryClient = useQueryClient();

  const [label, setLabel] = useState(node.label ?? '');
  // HTTP fields
  const [httpMethod, setHttpMethod] = useState<NonNullable<HttpNode['method']>>(
    node.type === 'http' ? (node.method ?? 'GET') : 'GET',
  );
  const [httpUrl, setHttpUrl] = useState(node.type === 'http' ? node.url : '');
  const [httpHeadersJson, setHttpHeadersJson] = useState(
    node.type === 'http' ? JSON.stringify(node.headers ?? {}, null, 2) : '{}',
  );
  const [httpBodyText, setHttpBodyText] = useState(
    node.type === 'http' && node.body != null
      ? typeof node.body === 'string'
        ? node.body
        : JSON.stringify(node.body, null, 2)
      : '',
  );
  // Python fields
  const [pyInputsJson, setPyInputsJson] = useState(
    node.type === 'python' ? JSON.stringify(node.inputs ?? {}, null, 2) : '{}',
  );
  const [pyCode, setPyCode] = useState(node.type === 'python' ? node.code : '');
  // Agent fields
  const [agentModel, setAgentModel] = useState(
    node.type === 'agent' ? (node.model ?? DEFAULT_AGENT_MODEL) : DEFAULT_AGENT_MODEL,
  );
  const [agentTemp, setAgentTemp] = useState(
    node.type === 'agent' ? String(node.temperature ?? 0.2) : '0.2',
  );
  const [agentMaxSteps, setAgentMaxSteps] = useState(
    node.type === 'agent' ? String(node.max_steps ?? 5) : '5',
  );
  const [agentSystemPrompt, setAgentSystemPrompt] = useState(
    node.type === 'agent' ? (node.system_prompt ?? '') : '',
  );
  const [agentUserPrompt, setAgentUserPrompt] = useState(
    node.type === 'agent' ? node.user_prompt : '',
  );
  // Condition fields
  const [conditionExpr, setConditionExpr] = useState(
    node.type === 'condition' ? node.expression : '',
  );
  // Shared timeout for HTTP / Python
  const [timeoutSec, setTimeoutSec] = useState(
    node.type === 'http' || node.type === 'python' ? String(node.timeout_sec ?? 30) : '30',
  );

  const [formError, setFormError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  useEffect(() => {
    setLabel(node.label ?? '');
    setFormError(null);
    setSaveMessage(null);
    if (node.type === 'http') {
      setHttpMethod(node.method ?? 'GET');
      setHttpUrl(node.url);
      setHttpHeadersJson(JSON.stringify(node.headers ?? {}, null, 2));
      setHttpBodyText(
        node.body == null
          ? ''
          : typeof node.body === 'string'
            ? node.body
            : JSON.stringify(node.body, null, 2),
      );
      setTimeoutSec(String(node.timeout_sec ?? 30));
    } else if (node.type === 'python') {
      setPyInputsJson(JSON.stringify(node.inputs ?? {}, null, 2));
      setPyCode(node.code);
      setTimeoutSec(String(node.timeout_sec ?? 30));
    } else if (node.type === 'agent') {
      setAgentModel(node.model ?? DEFAULT_AGENT_MODEL);
      setAgentTemp(String(node.temperature ?? 0.2));
      setAgentMaxSteps(String(node.max_steps ?? 5));
      setAgentSystemPrompt(node.system_prompt ?? '');
      setAgentUserPrompt(node.user_prompt);
    } else if (node.type === 'condition') {
      setConditionExpr(node.expression);
    }
  }, [node]);

  const saveMutation = useMutation({
    mutationFn: async ({ spec, note, deleted }: SaveArgs) => {
      const { data, error } = await saveWorkflowApiWorkflowsPost({
        body: {
          id: workflow.id,
          spec,
          note,
        },
      });
      if (error || !data) throw new Error('ノードの保存に失敗しました');
      return { saved: data, deleted };
    },
    onSuccess: ({ saved, deleted }) => {
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ['workflows'] });
      void queryClient.invalidateQueries({ queryKey: ['workflow', saved.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-yaml', saved.id] });
      void queryClient.invalidateQueries({ queryKey: ['workflow-versions', saved.id] });
      if (deleted) {
        onNodeDeleted();
      } else {
        setSaveMessage(`保存しました (v${saved.version})`);
      }
    },
    onError: (err) => {
      setFormError(err instanceof Error ? err.message : '保存エラーが発生しました');
    },
  });

  function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setFormError(null);
    setSaveMessage(null);

    let updated: AnyWorkflowNode;
    try {
      if (node.type === 'http') {
        const parsedHeaders = JSON.parse(httpHeadersJson || '{}') as Record<string, string>;
        let parsedBody: unknown = null;
        if (httpBodyText.trim()) {
          try {
            parsedBody = JSON.parse(httpBodyText);
          } catch {
            parsedBody = httpBodyText;
          }
        }
        const httpNode: HttpNode = {
          ...node,
          label: label.trim(),
          method: httpMethod,
          url: httpUrl.trim(),
          headers: parsedHeaders,
          body: parsedBody,
          timeout_sec: Math.min(120, Math.max(1, Number(timeoutSec) || 30)),
        };
        updated = httpNode;
      } else if (node.type === 'python') {
        const parsedInputs = JSON.parse(pyInputsJson || '{}') as Record<string, unknown>;
        if (!pyCode.trim()) throw new Error('Python コードを入力してください');
        const pyNode: PythonNode = {
          ...node,
          label: label.trim(),
          inputs: parsedInputs,
          code: pyCode,
          timeout_sec: Math.min(120, Math.max(1, Number(timeoutSec) || 30)),
        };
        updated = pyNode;
      } else if (node.type === 'agent') {
        if (!agentUserPrompt.trim()) throw new Error('User Prompt を入力してください');
        const agNode: AgentNode = {
          ...node,
          label: label.trim(),
          model: agentModel.trim() || DEFAULT_AGENT_MODEL,
          temperature: Math.min(2, Math.max(0, Number(agentTemp) || 0)),
          max_steps: Math.min(20, Math.max(1, Number(agentMaxSteps) || 5)),
          system_prompt: agentSystemPrompt,
          user_prompt: agentUserPrompt,
        };
        updated = agNode;
      } else {
        if (!conditionExpr.trim()) throw new Error('条件式を入力してください');
        const condNode: ConditionNode = {
          id: node.id,
          type: 'condition',
          label: label.trim(),
          expression: conditionExpr.trim(),
        };
        updated = condNode;
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '入力値が不正です');
      return;
    }

    const nextSpec = upsertNodeInSpec(workflow.spec, updated);
    saveMutation.mutate({
      spec: nextSpec,
      note: `ノード編集: ${updated.id}`,
    });
  }

  function handleDeleteNode() {
    if (workflow.spec.nodes.length <= 1) {
      setFormError('ワークフローには最低1つのノードが必要です');
      return;
    }
    const nextSpec = removeNodeFromSpec(workflow.spec, node.id);
    saveMutation.mutate({
      spec: nextSpec,
      note: `ノード削除: ${node.id}`,
      deleted: true,
    });
  }

  function handleCodeKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== 'Tab') return;
    e.preventDefault();
    const target = e.currentTarget;
    const start = target.selectionStart;
    const end = target.selectionEnd;
    const next = `${pyCode.slice(0, start)}    ${pyCode.slice(end)}`;
    setPyCode(next);
    requestAnimationFrame(() => {
      target.selectionStart = start + 4;
      target.selectionEnd = start + 4;
    });
  }

  const outgoingEdges = (workflow.spec.edges ?? []).filter((e) => e.source === node.id);

  function handleBranchChange(target: string, value: string) {
    const nextSpec = updateEdgeConditionInSpec(
      workflow.spec,
      node.id,
      target,
      value === '' ? null : value,
    );
    saveMutation.mutate({
      spec: nextSpec,
      note: `分岐条件更新: ${node.id} -> ${target}`,
    });
  }

  return (
    <section className="panel-section">
      <div className="chat-header-row">
        <h2>Node Editor</h2>
        <span className="wf-badge">
          {node.type} · {node.id}
        </span>
      </div>

      <form onSubmit={handleSubmit} className="node-editor-form">
        <div className="form-field">
          <label className="field-label" htmlFor={`${baseId}-label`}>
            表示ラベル (label)
          </label>
          <input
            id={`${baseId}-label`}
            type="text"
            className="field-input"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </div>

        {node.type === 'http' && (
          <>
            <div className="form-row-2">
              <div className="form-field">
                <label className="field-label" htmlFor={`${baseId}-method`}>
                  Method
                </label>
                <select
                  id={`${baseId}-method`}
                  className="field-input"
                  value={httpMethod}
                  onChange={(e) => setHttpMethod(e.target.value as NonNullable<HttpNode['method']>)}
                >
                  <option value="GET">GET</option>
                  <option value="POST">POST</option>
                  <option value="PUT">PUT</option>
                  <option value="PATCH">PATCH</option>
                  <option value="DELETE">DELETE</option>
                </select>
              </div>
              <div className="form-field">
                <label className="field-label" htmlFor={`${baseId}-timeout`}>
                  Timeout (秒)
                </label>
                <input
                  id={`${baseId}-timeout`}
                  type="number"
                  min={1}
                  max={120}
                  className="field-input"
                  value={timeoutSec}
                  onChange={(e) => setTimeoutSec(e.target.value)}
                />
              </div>
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-url`}>
                URL（{'{{ inputs.x }}'} / {'{{ secrets.KEY }}'} 利用可）
              </label>
              <input
                id={`${baseId}-url`}
                type="text"
                className="field-input"
                value={httpUrl}
                onChange={(e) => setHttpUrl(e.target.value)}
                required
              />
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-headers`}>
                Headers (JSON)
              </label>
              <textarea
                id={`${baseId}-headers`}
                className="field-textarea code-textarea"
                rows={3}
                value={httpHeadersJson}
                onChange={(e) => setHttpHeadersJson(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-body`}>
                Body (JSON または テキスト・任意)
              </label>
              <textarea
                id={`${baseId}-body`}
                className="field-textarea code-textarea"
                rows={3}
                value={httpBodyText}
                onChange={(e) => setHttpBodyText(e.target.value)}
              />
            </div>
          </>
        )}

        {node.type === 'python' && (
          <>
            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-py-timeout`}>
                Timeout (秒・最大120)
              </label>
              <input
                id={`${baseId}-py-timeout`}
                type="number"
                min={1}
                max={120}
                className="field-input"
                value={timeoutSec}
                onChange={(e) => setTimeoutSec(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-py-inputs`}>
                Inputs マッピング (JSON)
              </label>
              <textarea
                id={`${baseId}-py-inputs`}
                className="field-textarea code-textarea"
                rows={3}
                value={pyInputsJson}
                onChange={(e) => setPyInputsJson(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-py-code`}>
                Python コード（`inputs` 参照 → `result` に代入）
              </label>
              <textarea
                id={`${baseId}-py-code`}
                className="field-textarea code-textarea"
                rows={8}
                value={pyCode}
                onChange={(e) => setPyCode(e.target.value)}
                onKeyDown={handleCodeKeyDown}
                required
              />
            </div>
          </>
        )}

        {node.type === 'agent' && (
          <>
            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-model`}>
                Model
              </label>
              <select
                id={`${baseId}-model`}
                className="field-input"
                value={agentModel}
                onChange={(e) => setAgentModel(e.target.value)}
              >
                {AGENT_MODEL_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
                {!AGENT_MODEL_OPTIONS.some((opt) => opt.value === agentModel) && (
                  <option value={agentModel}>{agentModel}（カスタム / 旧指定）</option>
                )}
              </select>
            </div>

            <div className="form-row-2">
              <div className="form-field">
                <label className="field-label" htmlFor={`${baseId}-temp`}>
                  Temperature (0〜2)
                </label>
                <input
                  id={`${baseId}-temp`}
                  type="number"
                  step="0.1"
                  min={0}
                  max={2}
                  className="field-input"
                  value={agentTemp}
                  onChange={(e) => setAgentTemp(e.target.value)}
                />
              </div>
              <div className="form-field">
                <label className="field-label" htmlFor={`${baseId}-steps`}>
                  Max Steps
                </label>
                <input
                  id={`${baseId}-steps`}
                  type="number"
                  min={1}
                  max={20}
                  className="field-input"
                  value={agentMaxSteps}
                  onChange={(e) => setAgentMaxSteps(e.target.value)}
                />
              </div>
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-sys`}>
                System Prompt
              </label>
              <textarea
                id={`${baseId}-sys`}
                className="field-textarea"
                rows={3}
                value={agentSystemPrompt}
                onChange={(e) => setAgentSystemPrompt(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-user`}>
                User Prompt（{'{{ nodes.xxx.output }}'} 利用可）
              </label>
              <textarea
                id={`${baseId}-user`}
                className="field-textarea"
                rows={4}
                value={agentUserPrompt}
                onChange={(e) => setAgentUserPrompt(e.target.value)}
                required
              />
            </div>
          </>
        )}

        {node.type === 'condition' && (
          <>
            <div className="form-field">
              <label className="field-label" htmlFor={`${baseId}-expr`}>
                条件式（例: {'{{ inputs.score }} >= 80'}）
              </label>
              <input
                id={`${baseId}-expr`}
                type="text"
                className="field-input code-textarea"
                value={conditionExpr}
                onChange={(e) => setConditionExpr(e.target.value)}
                required
              />
            </div>

            {outgoingEdges.length > 0 && (
              <div className="form-field">
                <span className="field-label">出力エッジの分岐条件</span>
                <div className="inline-form-col">
                  {outgoingEdges.map((edge) => (
                    <div key={`${edge.source}-${edge.target}`} className="edge-cond-row">
                      <code>→ {edge.target}</code>
                      <select
                        aria-label={`${edge.target} の分岐条件`}
                        className="field-input"
                        style={{ inlineSize: 'auto', paddingBlock: '0.2rem' }}
                        value={edge.condition ?? ''}
                        onChange={(e) => handleBranchChange(edge.target, e.target.value)}
                      >
                        <option value="true">true</option>
                        <option value="false">false</option>
                        <option value="">条件なし</option>
                      </select>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}

        {formError && (
          <p role="alert" style={{ margin: 0, fontSize: '0.8rem', color: 'var(--status-err)' }}>
            {formError}
          </p>
        )}

        <div className="tool-card-actions">
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={saveMutation.isPending}
          >
            {saveMutation.isPending ? '保存中...' : 'ノード設定を保存'}
          </button>
          <button
            type="button"
            className="btn btn-sm btn-danger"
            disabled={saveMutation.isPending || workflow.spec.nodes.length <= 1}
            onClick={handleDeleteNode}
          >
            ノード削除
          </button>
        </div>

        {saveMessage && (
          <p aria-live="polite" className="tool-card-meta">
            {saveMessage}
          </p>
        )}
      </form>

      <details className="tool-yaml-details">
        <summary>Raw JSON を表示</summary>
        <pre className="code-block" style={{ maxBlockSize: '160px', overflowY: 'auto' }}>
          {JSON.stringify(node, null, 2)}
        </pre>
      </details>
    </section>
  );
}
