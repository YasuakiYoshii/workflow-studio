"""Workflow architect agent supporting Claude Agent SDK, OpenAI-compat, and mock."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.runs import public as runs_public
from app.shared.claude_client import run_claude_query
from app.shared.config import get_settings
from app.workflows import public as workflows_public
from app.workflows.schema import (
    AgentNode,
    ConditionNode,
    HttpNode,
    PythonNode,
    WorkflowEdge,
    WorkflowInputDef,
    WorkflowSpec,
)

ASSISTANT_MODEL = "claude-haiku-5-5"


@dataclass
class AssistantDeps:
    workflow_id: str | None = None
    selected_node_id: str | None = None
    last_run_error: str | None = None


class WorkflowProposalPayload(BaseModel):
    summary: str = Field(..., description="変更案の短い要約（日本語）")
    spec: WorkflowSpec


class ClaudeAssistantTurnOutput(BaseModel):
    reply: str = Field(..., description="ユーザーへの簡潔な日本語回答")
    proposal: WorkflowProposalPayload | None = Field(
        default=None,
        description="ワークフローの新規作成や変更を提案する場合のみ設定。質問回答のみなら null。",
    )


workflow_agent: Agent[AssistantDeps, str] = Agent(
    deps_type=AssistantDeps,
    instructions=(
        "あなたは React Flow ベースのワークフロー設計アシスタントです（日本語で回答）。\n"
        "- 現在のワークフローを確認するときは `get_current_workflow` を使ってください。\n"
        "- 新規作成や修正を提案するときは必ず `propose_workflow_spec` を呼び出してください。\n"
        "- このツールは Pydantic + DAG 検証済みの変更案カード（Applyボタン付）を表示します。\n"
        "- ユーザーからテスト実行を頼まれたら `run_current_workflow` を使ってください。\n"
        "- ノード種別は `http`, `python`, `agent`, `condition` の4種類です。"
        "Python ノードでは `inputs` 辞書を受け取り `result` 変数に結果を代入してください。\n"
        "- 回答は簡潔かつ分かりやすく説明してください。"
    ),
)


@workflow_agent.instructions
def _inject_live_context(ctx: RunContext[AssistantDeps]) -> str:
    parts: list[str] = []
    if ctx.deps.workflow_id:
        parts.append(f"現在開いているワークフローID: {ctx.deps.workflow_id}")
    if ctx.deps.selected_node_id:
        parts.append(f"ユーザーが選択中のノードID: {ctx.deps.selected_node_id}")
    if ctx.deps.last_run_error:
        parts.append(f"直近の実行エラー: {ctx.deps.last_run_error}")
    return "\n".join(parts)


@workflow_agent.tool
def get_current_workflow(ctx: RunContext[AssistantDeps]) -> dict[str, Any]:
    """現在キャンバスで開いているワークフローの定義（YAML）とメタデータを取得する。"""
    if not ctx.deps.workflow_id:
        return {"found": False, "message": "現在選択されているワークフローがありません。"}
    record = workflows_public.get_workflow(ctx.deps.workflow_id)
    if record is None:
        return {"found": False, "message": f"Workflow not found: {ctx.deps.workflow_id}"}
    return {
        "found": True,
        "id": record.id,
        "version": record.version,
        "name": record.spec.name,
        "yaml": record.spec.to_yaml(),
    }


@workflow_agent.tool
def propose_workflow_spec(
    ctx: RunContext[AssistantDeps],
    spec: WorkflowSpec,
    summary: str,
) -> dict[str, Any]:
    """Pydantic + DAG 検証済みのワークフロー変更案を作成し、チャット内に Apply カードを表示する。"""
    return {
        "valid": True,
        "target_workflow_id": ctx.deps.workflow_id,
        "summary": summary,
        "node_count": len(spec.nodes),
        "spec": spec.model_dump(mode="json", exclude_none=True),
        "yaml_text": spec.to_yaml(),
    }


@workflow_agent.tool
async def run_current_workflow(
    ctx: RunContext[AssistantDeps],
    inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """現在のワークフローをテスト実行し、結果（出力・エラー）を返す。"""
    if not ctx.deps.workflow_id:
        return {"ok": False, "error": "実行対象のワークフローが選択されていません。"}
    record = await runs_public.create_run(
        workflow_id=ctx.deps.workflow_id,
        inputs=inputs or {},
        wait=True,
    )
    return record.model_dump(mode="json")


@workflow_agent.tool
def get_run_result(_ctx: RunContext[AssistantDeps], run_id: str) -> dict[str, Any]:
    """指定した run_id の実行結果を取得する。"""
    record = runs_public.get_run(run_id)
    if record is None:
        return {"found": False, "error": f"Run not found: {run_id}"}
    return record.model_dump(mode="json")


def build_fallback_spec(prompt: str) -> WorkflowSpec:
    """Deterministic workflow proposal for mock mode."""
    first_line = prompt.strip().splitlines()[0][:28] if prompt.strip() else "AI生成ワークフロー"
    wants_branch = any(k in prompt.lower() for k in ("分岐", "条件", "if", "condition", "branch"))

    if wants_branch:
        return WorkflowSpec(
            name=f"AI案: {first_line}",
            description=f"チャットから生成（条件分岐あり）: {prompt[:140]}",
            inputs={
                "score": WorkflowInputDef(
                    type="number",
                    required=True,
                    default=85,
                    description="判定用スコア",
                ),
                "topic": WorkflowInputDef(
                    type="string",
                    required=True,
                    default=first_line,
                    description="処理対象トピック",
                ),
            },
            nodes=[
                PythonNode(
                    id="prepare_input",
                    label="Pythonスコア算出",
                    inputs={"score": "{{ inputs.score }}", "topic": "{{ inputs.topic }}"},
                    code=(
                        "score = float(inputs.get('score', 0))\n"
                        "result = {'score': score, 'topic': inputs.get('topic', '')}\n"
                    ),
                ),
                ConditionNode(
                    id="score_gate",
                    label="しきい値判定 (>= 80)",
                    expression="{{ nodes.prepare_input.output.result.score }} >= 80",
                ),
                AgentNode(
                    id="high_path",
                    label="詳細レポート生成",
                    model="sonnet",
                    system_prompt="スコアが高い項目について深掘りレポートを作成してください。",
                    user_prompt="対象: {{ inputs.topic }}\n結果: {{ nodes.prepare_input.output }}",
                ),
                AgentNode(
                    id="low_path",
                    label="改善提案生成",
                    model="sonnet",
                    system_prompt="改善ポイントを3点に絞って提案してください。",
                    user_prompt="対象: {{ inputs.topic }}\n結果: {{ nodes.prepare_input.output }}",
                ),
            ],
            edges=[
                WorkflowEdge(source="prepare_input", target="score_gate"),
                WorkflowEdge(source="score_gate", target="high_path", condition="true"),
                WorkflowEdge(source="score_gate", target="low_path", condition="false"),
            ],
            outputs={
                "high": "{{ nodes.high_path.output.text }}",
                "low": "{{ nodes.low_path.output.text }}",
            },
        )

    return WorkflowSpec(
        name=f"AI案: {first_line}",
        description=f"チャットから生成: {prompt[:140]}",
        inputs={
            "query": WorkflowInputDef(
                type="string",
                required=True,
                default=first_line,
                description="実行時の入力パラメータ",
            )
        },
        nodes=[
            HttpNode(
                id="fetch_source",
                label="外部API取得",
                method="GET",
                url="https://jsonplaceholder.typicode.com/todos/1",
            ),
            PythonNode(
                id="process_data",
                label="Python前処理",
                inputs={
                    "query": "{{ inputs.query }}",
                    "data": "{{ nodes.fetch_source.output.body }}",
                },
                code=(
                    "result = {\n"
                    "    'query': inputs.get('query'),\n"
                    "    'source': inputs.get('data'),\n"
                    "}\n"
                ),
            ),
            AgentNode(
                id="ai_agent",
                label="AIエージェント処理",
                model="sonnet",
                system_prompt="与えられた前処理データをもとに簡潔に日本語で回答してください。",
                user_prompt=f"依頼: {prompt}\n\nデータ:\n{{{{ nodes.process_data.output }}}}",
            ),
        ],
        edges=[
            WorkflowEdge(source="fetch_source", target="process_data"),
            WorkflowEdge(source="process_data", target="ai_agent"),
        ],
        outputs={"result": "{{ nodes.ai_agent.output.text }}"},
    )


def _extract_latest_user_text(messages: list[ModelMessage]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, ModelRequest):
            for part in reversed(msg.parts):
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    return "ワークフローを作成"


def _format_transcript(messages: list[ModelMessage]) -> str:
    lines: list[str] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    lines.append(f"User: {part.content}")
        else:
            for part in msg.parts:
                if isinstance(part, TextPart) and part.content:
                    lines.append(f"Assistant: {part.content}")
    return "\n".join(lines[-12:])


def _has_proposal_tool_return(messages: list[ModelMessage]) -> bool:
    if not messages:
        return False
    last = messages[-1]
    if isinstance(last, ModelRequest):
        return any(
            isinstance(part, ToolReturnPart) and part.tool_name == "propose_workflow_spec"
            for part in last.parts
        )
    return False


def _build_claude_system_prompt(deps: AssistantDeps) -> str:
    context_lines: list[str] = [
        "あなたは React Flow ベースのワークフロー設計アシスタントです。",
        "日本語で簡潔に回答してください。",
        "ノード種別は `http`, `python`, `agent`, `condition` の4種類です。",
        "AIエージェントノードのデフォルト model は `claude-sonnet-5-5` "
        "（軽量用途は `claude-haiku-5-5`、難問は `claude-opus-5-5`）を使ってください。",
        "Python ノードでは `inputs` 辞書を受け取り、結果を必ず `result` 変数に代入してください。",
        "ワークフローの作成・変更・修正を依頼されたときは、必ず `proposal` に完全な "
        "`WorkflowSpec`（DAG・循環なし）を入れてください。",
        "単なる質問や説明依頼のときは `proposal` を null にして `reply` だけで回答してください。",
    ]
    if deps.workflow_id:
        record = workflows_public.get_workflow(deps.workflow_id)
        if record is not None:
            context_lines.append(
                f"\n現在開いているワークフロー (id={record.id}, v{record.version}) の YAML:\n"
                f"```yaml\n{record.spec.to_yaml()}```"
            )
    if deps.selected_node_id:
        context_lines.append(f"選択中のノードID: {deps.selected_node_id}")
    if deps.last_run_error:
        context_lines.append(f"直近の実行エラー: {deps.last_run_error}")
    return "\n".join(context_lines)


def _build_claude_sdk_model(deps: AssistantDeps) -> FunctionModel:
    """Bridge Claude Agent SDK structured output into PydanticAI + VercelAIAdapter."""
    pending_reply: list[str] = []

    async def _run_turn(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if _has_proposal_tool_return(messages):
            reply = (
                pending_reply.pop(0)
                if pending_reply
                else "ワークフロー案を作成しました。カードの「キャンバスに適用」から反映できます。"
            )
            return ModelResponse(parts=[TextPart(content=reply)])

        transcript = _format_transcript(messages)
        try:
            claude_res = await run_claude_query(
                prompt=transcript or _extract_latest_user_text(messages),
                system_prompt=_build_claude_system_prompt(deps),
                model=ASSISTANT_MODEL,
                allowed_tools=[],
                max_turns=2,
                json_schema=ClaudeAssistantTurnOutput.model_json_schema(),
            )
        except Exception as exc:
            return ModelResponse(
                parts=[TextPart(content=f"Claude Agent SDK 呼び出しエラー:\n{exc}")]
            )

        if claude_res.structured_output is not None:
            parsed = ClaudeAssistantTurnOutput.model_validate(claude_res.structured_output)
        else:
            parsed = ClaudeAssistantTurnOutput(
                reply=claude_res.text or "応答を取得できませんでした。",
                proposal=None,
            )

        if parsed.proposal is not None:
            pending_reply.append(parsed.reply)
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="propose_workflow_spec",
                        args={
                            "spec": parsed.proposal.spec.model_dump(mode="json", exclude_none=True),
                            "summary": parsed.proposal.summary,
                        },
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(content=parsed.reply)])

    def _stream_turn(
        messages: list[ModelMessage],
        info: AgentInfo,
    ) -> AsyncIterator[str | DeltaToolCalls]:
        async def _gen() -> AsyncIterator[str | DeltaToolCalls]:
            resp = await _run_turn(messages, info)
            for idx, part in enumerate(resp.parts):
                if isinstance(part, TextPart):
                    yield part.content
                elif isinstance(part, ToolCallPart):
                    args_str = (
                        part.args
                        if isinstance(part.args, str)
                        else json.dumps(part.args, ensure_ascii=False)
                    )
                    yield {idx: DeltaToolCall(name=part.tool_name, json_args=args_str)}

        return _gen()

    return FunctionModel(_run_turn, stream_function=_stream_turn)


def _local_mock_model(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    if _has_proposal_tool_return(messages):
        return ModelResponse(
            parts=[
                TextPart(
                    content=(
                        "ワークフローの変更案を作成しました（Pydantic＋DAG検証済み）。\n"
                        "カードの「キャンバスに適用」を押すと React Flow に反映されます。"
                    )
                )
            ]
        )

    prompt = _extract_latest_user_text(messages)
    spec = build_fallback_spec(prompt)
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name="propose_workflow_spec",
                args={
                    "spec": spec.model_dump(mode="json", exclude_none=True),
                    "summary": f"「{spec.name}」（{len(spec.nodes)}ノード）のワークフロー案",
                },
            )
        ]
    )


def _build_local_mock_stream(
    messages: list[ModelMessage],
    _info: AgentInfo,
) -> AsyncIterator[str | DeltaToolCalls]:
    async def _gen() -> AsyncIterator[str | DeltaToolCalls]:
        if _has_proposal_tool_return(messages):
            for chunk in (
                "ワークフローの変更案を作成しました（Pydantic＋DAG検証済み）。\n",
                "カードの「キャンバスに適用」を押すと React Flow に反映されます。",
            ):
                yield chunk
            return

        prompt = _extract_latest_user_text(messages)
        spec = build_fallback_spec(prompt)
        payload = {
            "spec": spec.model_dump(mode="json", exclude_none=True),
            "summary": f"「{spec.name}」（{len(spec.nodes)}ノード）のワークフロー案",
        }
        yield {
            0: DeltaToolCall(
                name="propose_workflow_spec",
                json_args=json.dumps(payload, ensure_ascii=False),
            )
        }

    return _gen()


def resolve_model(deps: AssistantDeps | None = None) -> Model:
    settings = get_settings()
    if settings.llm_backend == "claude_sdk":
        return _build_claude_sdk_model(deps or AssistantDeps())
    if settings.llm_backend == "openai_compat" and settings.llm_api_key:
        provider = OpenAIProvider(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
        )
        return OpenAIChatModel(settings.llm_default_model, provider=provider)
    return FunctionModel(_local_mock_model, stream_function=_build_local_mock_stream)
