import {
  GenericToolCard,
  createProposalToolRenderer,
} from '@/features/assistant/WorkflowProposalCard';
import {
  clearThreadApiAssistantThreadsWorkflowIdDelete,
  getThreadApiAssistantThreadsWorkflowIdGet,
  saveThreadApiAssistantThreadsWorkflowIdPut,
} from '@/shared/api/gen/sdk.gen';
import type { WorkflowRecord } from '@/shared/api/gen/types.gen';
import { type UIMessage, useChat } from '@ai-sdk/react';
import {
  AssistantRuntimeProvider,
  ComposerPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
} from '@assistant-ui/react';
import { useAISDKRuntime } from '@assistant-ui/react-ai-sdk';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { DefaultChatTransport } from 'ai';
import { useMemo, useRef } from 'react';

type AssistantPanelProps = {
  currentWorkflow: WorkflowRecord | null;
  selectedNodeId: string | null;
  lastRunError: string | null;
  onWorkflowSaved: (workflowId: string) => void;
};

type ChatThreadInnerProps = {
  workflowId: string;
  initialMessages: UIMessage[];
  currentWorkflow: WorkflowRecord | null;
  selectedNodeId: string | null;
  lastRunError: string | null;
  onWorkflowSaved: (workflowId: string) => void;
};

function AssistantChatThread({
  workflowId,
  initialMessages,
  currentWorkflow,
  selectedNodeId,
  lastRunError,
  onWorkflowSaved,
}: ChatThreadInnerProps) {
  const queryClient = useQueryClient();
  const contextRef = useRef({ workflowId, selectedNodeId, lastRunError });
  contextRef.current = { workflowId, selectedNodeId, lastRunError };

  const transport = useMemo(
    () =>
      new DefaultChatTransport({
        api: '/api/assistant/chat',
        body: () => ({
          workflow_id: contextRef.current.workflowId,
          selected_node_id: contextRef.current.selectedNodeId,
          last_run_error: contextRef.current.lastRunError,
        }),
      }),
    [],
  );

  const chat = useChat({
    id: `wf-chat-${workflowId}`,
    messages: initialMessages,
    transport,
    onFinish: ({ messages }) => {
      void saveThreadApiAssistantThreadsWorkflowIdPut({
        path: { workflow_id: workflowId },
        body: {
          messages: messages as unknown as Array<Record<string, unknown>>,
        },
      });
    },
  });

  const runtime = useAISDKRuntime(chat);

  const ProposalToolCard = useMemo(
    () =>
      createProposalToolRenderer({
        currentWorkflow,
        onWorkflowApplied: onWorkflowSaved,
      }),
    [currentWorkflow, onWorkflowSaved],
  );

  const UserMessage = useMemo(
    () =>
      function UserMessageBubble() {
        return (
          <MessagePrimitive.Root className="chat-msg chat-msg-user">
            <div className="chat-role">You</div>
            <div className="chat-bubble chat-bubble-user">
              <MessagePrimitive.Parts />
            </div>
          </MessagePrimitive.Root>
        );
      },
    [],
  );

  const AssistantMessage = useMemo(
    () =>
      function AssistantMessageBubble() {
        return (
          <MessagePrimitive.Root className="chat-msg chat-msg-assistant">
            <div className="chat-role">AI Architect</div>
            <div className="chat-bubble chat-bubble-assistant">
              <MessagePrimitive.Parts
                components={{
                  tools: {
                    by_name: {
                      propose_workflow_spec: ProposalToolCard,
                    },
                    Fallback: GenericToolCard,
                  },
                }}
              />
            </div>
          </MessagePrimitive.Root>
        );
      },
    [ProposalToolCard],
  );

  async function handleClearHistory() {
    chat.setMessages([]);
    await clearThreadApiAssistantThreadsWorkflowIdDelete({
      path: { workflow_id: workflowId },
    });
    void queryClient.invalidateQueries({ queryKey: ['assistant-thread', workflowId] });
  }

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <div className="chat-header-row">
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
          <h2>AI Workflow Chat</h2>
          <span className="wf-badge">Haiku 5.5</span>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void handleClearHistory()}>
          Clear
        </button>
      </div>

      <ThreadPrimitive.Root className="chat-thread-root">
        <ThreadPrimitive.Viewport className="chat-viewport">
          <ThreadPrimitive.Empty>
            <div className="chat-empty">
              <p>チャットでワークフローの作成・修正・テスト実行ができます。</p>
              <div className="chat-suggestions">
                <ThreadPrimitive.Suggestion
                  prompt="条件分岐のあるワークフローを作って"
                  send
                  asChild
                >
                  <button type="button" className="btn btn-sm">
                    条件分岐フローを提案
                  </button>
                </ThreadPrimitive.Suggestion>
                <ThreadPrimitive.Suggestion
                  prompt="API取得→Python集計→AI要約のワークフローを作って"
                  send
                  asChild
                >
                  <button type="button" className="btn btn-sm">
                    API→Python→AI 構成を提案
                  </button>
                </ThreadPrimitive.Suggestion>
              </div>
            </div>
          </ThreadPrimitive.Empty>

          <ThreadPrimitive.Messages
            components={{
              UserMessage,
              AssistantMessage,
            }}
          />
        </ThreadPrimitive.Viewport>

        <ComposerPrimitive.Root className="chat-composer">
          <ComposerPrimitive.Input
            className="field-textarea chat-input"
            rows={2}
            placeholder="例: スコア80以上で分岐するノードを追加して..."
            aria-label="AIアシスタントへのメッセージ"
          />
          <div className="chat-composer-actions">
            <ComposerPrimitive.Send asChild>
              <button type="submit" className="btn btn-primary btn-sm">
                Send
              </button>
            </ComposerPrimitive.Send>
            <ComposerPrimitive.Cancel asChild>
              <button type="button" className="btn btn-sm">
                Stop
              </button>
            </ComposerPrimitive.Cancel>
          </div>
        </ComposerPrimitive.Root>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}

export function AssistantPanel({
  currentWorkflow,
  selectedNodeId,
  lastRunError,
  onWorkflowSaved,
}: AssistantPanelProps) {
  const workflowId = currentWorkflow?.id ?? 'default';

  const threadQuery = useQuery({
    queryKey: ['assistant-thread', workflowId],
    enabled: Boolean(currentWorkflow),
    queryFn: async () => {
      const { data, error } = await getThreadApiAssistantThreadsWorkflowIdGet({
        path: { workflow_id: workflowId },
      });
      if (error || !data) return [] as UIMessage[];
      return (data.messages ?? []) as unknown as UIMessage[];
    },
  });

  return (
    <section className="panel-section chat-panel">
      {!currentWorkflow || threadQuery.isLoading ? (
        <p style={{ margin: 0, fontSize: '0.82rem', color: 'var(--text-muted)' }}>
          チャットスレッドを読み込み中...
        </p>
      ) : (
        <AssistantChatThread
          key={workflowId}
          workflowId={workflowId}
          initialMessages={threadQuery.data ?? []}
          currentWorkflow={currentWorkflow}
          selectedNodeId={selectedNodeId}
          lastRunError={lastRunError}
          onWorkflowSaved={onWorkflowSaved}
        />
      )}
    </section>
  );
}
