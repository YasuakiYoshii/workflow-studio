# Observability & Logging Standard (OpenTelemetry-Based)

> **用途**: Web API / 非同期ワーカー / AIエージェント / MCP サーバーを含むモダンアプリケーション共通の **ログ・トレース・メトリクス設計標準**。特定クラウドや APM ベンダーに依存せず、他プロジェクトへそのまま流用できることを目的とする。
> **準拠ベース**: OpenTelemetry (OTel) Semantic Conventions (Core + `open-telemetry/semantic-conventions-genai`) / W3C Trace Context。

---

## 1. 基本思想：3つのシグナルの役割と使い分け

オブザーバビリティは **Traces / Metrics / Logs** の 3 シグナルを **同一の `trace_id`・`span_id`・`Resource` で相関させる** ことで機能する。

| シグナル | 主な用途 | カーディナリティ許容 | コスト特性 | 代表例 |
| :--- | :--- | :--- | :--- | :--- |
| **Traces** (Span / Event) | 処理経路の可視化、ボトルネック特定、分散呼び出しの因果関係 | 高（IDやパラメータを持てる） | 中〜高（サンプリングで制御） | 1リクエスト → キュー → DAGノード → LLM呼出 → DB |
| **Metrics** (Counter / Histogram / Gauge) | 監視・アラート・ダッシュボード・SLO計測・LLMコスト集計 | **厳格に低**（`user_id` 等は禁止） | **極低**（集約済み数値） | QPS、P95レイテンシ、5xx率、トークン消費量 |
| **Logs** (Structured JSON) | 離散イベント、監査証跡、エラー原因の詳細調査、Wide Event | 高（全文・構造化JSON可） | 中〜高（ログ量・保持期間に比例） | 監査イベント、異常時の詳細コンテキスト、ビジネスイベント |

### 設計の3大原則
1. **Vendor-Neutral First**: アプリ側は OpenTelemetry 標準（OTLP + Semantic Conventions）のみに依存し、出力先（GCP / AWS / Datadog / Grafana / Langfuse 等）は Collector または Exporter で切り替える。
2. **Trace-First Correlation**: すべての構造化ログに `trace_id` / `span_id` を自動注入し、「ログから 1 クリックでトレースへ」「トレースから該当スパンのログへ」双方向に行き来できるようにする。
3. **Wide Events（Canonical Log Lines）**: 1処理の中で断片的な `INFO` ログを10行吐く代わりに、**処理の完了時に主要属性をすべて束ねた構造化ログ（または Span）を1件出す**ことで、検索性とコスト効率を最大化する。

---

## 2. OpenTelemetry Semantic Conventions 9大カテゴリ体系

OTel の属性は「どの層の観測か」によって明確な名前空間（Namespace）に分かれる。独自名を作る前に必ず以下の標準カテゴリを確認する。

```text
[0. Resource]          サービス・環境・クラウド・コンテナの固定メタデータ
   │
   ├── [1. HTTP]       Web API / 外部HTTP通信 (http.*, url.*, server.*)
   ├── [2. GenAI]      LLM推論・AIエージェント・ワークフロー・ツール (gen_ai.*)
   ├── [3. MCP / RPC]  MCPサーバー/クライアント・gRPC・JSON-RPC (mcp.*, rpc.*)
   ├── [4. Database]   SQL / NoSQL / Vector DB (db.*)
   ├── [5. Messaging]  非同期キュー・Pub/Sub・タスクワーカー (messaging.*)
   ├── [6. Exceptions] エラー分類・例外・スタックトレース (error.*, exception.*)
   ├── [7. Monitoring] ランタイム・OS・Golden Signals・SLO (process.*, system.*)
   └── [8. Client/Audit] ブラウザRUM・認証・セキュリティ監査 (browser.*, user.*, event.*)
```

---

### カテゴリ 0：Resource（全シグナル共通メタデータ）
すべての Trace / Metric / Log に自動付与される「発生源の身分証明書」。

| 属性名 | 必須度 | 例 | 説明 |
| :--- | :--- | :--- | :--- |
| `service.name` | **必須** | `workflow-studio-backend` | サービス識別名（マイクロサービス/ワーカー単位） |
| `service.version` | **必須** | `0.1.0` / Git SHA | デプロイリビジョン（リグレッション検知に必須） |
| `service.namespace` | 推奨 | `workflow-studio` | プロダクト・システム群の論理グループ |
| `deployment.environment.name` | **必須** | `local`, `staging`, `production` | 実行環境 |
| `cloud.provider` | 推奨 | `gcp`, `aws`, `azure` | クラウド種別 |
| `cloud.region` | 推奨 | `asia-northeast1` | リージョン |
| `faas.name` / `container.id` | 推奨 | Cloud Run リビジョン等 | 実行ランタイム識別子 |

---

### カテゴリ 1：OTel HTTP（Web API・外部 API 呼び出し）
- **対象**: FastAPI / Express 等の受信（Server）、`httpx` / `fetch` 等の送信（Client）。
- **Span 命名規約**:
  - Server: `{http.request.method} {http.route}`（例: `POST /api/workflows/{workflow_id}/rollback/{version}`）※生パスは高カーディナリティのため禁止
  - Client: `{http.request.method}`（例: `GET`）
- **主要属性**:

| 属性名 | 必須度 | 例 | 注意点 |
| :--- | :--- | :--- | :--- |
| `http.request.method` | **必須** | `GET`, `POST` | 大文字統一 |
| `http.route` | **必須(Server)** | `/api/runs/{run_id}` | テンプレートパスを使う |
| `http.response.status_code` | **必須** | `200`, `422`, `500` | 整数型 |
| `url.path` / `url.scheme` | 推奨 | `/api/runs/run_123`, `https` | クエリ文字列のシークレットはマスク |
| `server.address` / `server.port` | 推奨 | `api.example.com`, `443` | 外部API依存先分析に必須 |
| `network.protocol.version` | 任意 | `1.1`, `2` | HTTP/2・SSE調査用 |
| `error.type` | 条件必須 | `500`, `TimeoutError` | エラー発生時のみ付与 |

- **標準メトリクス**:
  - `http.server.request.duration` (Histogram, unit: `s`)
  - `http.client.request.duration` (Histogram, unit: `s`)
  - `http.server.active_requests` (UpDownCounter)
- **Span Status 規約**:
  - Server Span: **5xx のみ `ERROR`**（4xx はクライアント起因のため `UNSET` のままにするのが OTel 標準）。
  - Client Span: **4xx / 5xx ともに `ERROR`**。

---

### カテゴリ 2：OTel GenAI（LLM・AIエージェント・ワークフロー）
> 2026年より `open-telemetry/semantic-conventions-genai` として独立管理されている領域。AI アプリで最も重要。

- **Operation 種別（`gen_ai.operation.name`）と Span 命名**:

| 操作 (`gen_ai.operation.name`) | Span 命名規約 | 意味・使いどころ |
| :--- | :--- | :--- |
| `invoke_workflow` | `invoke_workflow {app.workflow.name}` | DAG / パイプライン全体の1実行 |
| `invoke_agent` | `invoke_agent {gen_ai.agent.name}` | AIエージェントの思考〜行動ループ全体 |
| `chat` | `chat {gen_ai.request.model}` | 単発の LLM チャット推論呼び出し |
| `embeddings` | `embeddings {gen_ai.request.model}` | ベクトル埋め込み生成 |
| `execute_tool` | `execute_tool {gen_ai.tool.name}` | ツール・Pythonサンドボックス・外部関数実行 |
| `plan` | `plan {gen_ai.agent.name}` | 計画立案・タスク分解フェーズ |

- **主要属性（`gen_ai.*`）**:

| 属性名 | 必須度 | 例 | 説明 |
| :--- | :--- | :--- | :--- |
| `gen_ai.provider.name` | **必須** | `anthropic`, `gcp.vertex_ai`, `openai` | プロバイダ識別子（旧 `gen_ai.system`） |
| `gen_ai.operation.name` | **必須** | `chat`, `invoke_agent`, `execute_tool` | 操作種別 |
| `gen_ai.request.model` | **必須** | `claude-haiku-5-5`, `claude-sonnet-5-5` | リクエストしたモデルID |
| `gen_ai.response.model` | 推奨 | `claude-haiku-5-5` | 実際に解決されたモデルID |
| `gen_ai.usage.input_tokens` | **必須** | `1420` | 入力トークン数 |
| `gen_ai.usage.output_tokens` | **必須** | `380` | 出力トークン数 |
| `gen_ai.response.finish_reasons` | 推奨 | `["end_turn"]`, `["tool_use"]` | 終了理由（上限切れ検知に重要） |
| `gen_ai.request.temperature` | 推奨 | `0.2` | 再現性確保 |
| `gen_ai.conversation.id` | 推奨 | `thread_wf_123` | チャットスレッド / セッション相関 |
| `gen_ai.agent.name` / `gen_ai.agent.id` | 推奨 | `workflow-architect` | エージェント識別 |
| `gen_ai.tool.name` / `gen_ai.tool.call.id` | 条件必須 | `propose_workflow_spec` | ツール実行時の相関 |

- **標準メトリクス（コスト・遅延監視の中核）**:
  - `gen_ai.client.token.usage` (Histogram/Counter, unit: `{token}`, attribute: `gen_ai.token.type` = `input` | `output`)
  - `gen_ai.client.operation.duration` (Histogram, unit: `s`)
  - `gen_ai.server.time_to_first_token` (Histogram, unit: `s`) — ストリーミング体感速度（TTFT）
  - カスタム推奨: `app.gen_ai.cost.usd` (Counter, unit: `USD`) — モデル別日次/月次コスト上限監視
- **プロンプト・出力の記録ポリシー（Opt-In 原則）**:
  - **デフォルト OFF**（PII・機密情報漏洩とログ課金爆発を防ぐため）。
  - 記録する場合は環境変数（例: `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`）で明示的に有効化し、属性マップではなく **Span Event / Structured Log Event** として出力、かつ機密マスキングを通す。

---

### カテゴリ 3：OTel MCP & RPC（Model Context Protocol / JSON-RPC / gRPC）
- **対象**: リモート MCP サーバー（`/mcp`）・MCP クライアント・内部 RPC。
- **Span 命名規約**: `{mcp.method.name} {target}`（例: `tools/call run_workflow`、`resources/read`）
- **主要属性**:

| 属性名 | 必須度 | 例 | 説明 |
| :--- | :--- | :--- | :--- |
| `mcp.method.name` | **必須** | `tools/call`, `tools/list`, `initialize` | MCP メソッド名 |
| `mcp.protocol.version` | 推奨 | `2025-06-18` | MCP プロトコル版 |
| `mcp.session.id` | 条件推奨 | `sess_abc` | ステートフル時のセッションID |
| `gen_ai.operation.name` | 条件推奨 | `execute_tool` | `tools/call` 時に付与して GenAI と統合 |
| `gen_ai.tool.name` | 条件必須 | `save_workflow` | 呼び出された MCP ツール名 |
| `rpc.system` | 推奨 | `jsonrpc`, `grpc` | 下位 RPC 基盤 |

- **コンテキスト伝播規約**:
  - Streamable HTTP: HTTP ヘッダの W3C `traceparent` / `tracestate` を伝播。
  - JSON-RPC / stdio: `params._meta.traceparent` に注入・抽出することで、外部 AI クライアント（Cursor / Claude 等）→ リモート MCP サーバー → 内部ワークフロー実行まで **1本のトレース** に繋ぐ。

---

### カテゴリ 4：OTel Database（SQL / NoSQL / Vector DB）
- **対象**: Firestore / PostgreSQL / DynamoDB / Redis / Vector Store。
- **Span 命名規約**: `{db.operation.name} {db.collection.name}`（例: `GET workflows`, `PUT workflow_versions`）
- **主要属性**:

| 属性名 | 必須度 | 例 | 注意点 |
| :--- | :--- | :--- | :--- |
| `db.system.name` | **必須** | `gcp.firestore`, `postgresql`, `local_json` | DBエンジン種別 |
| `db.namespace` | 推奨 | `default` / DB名 | 論理DB名 |
| `db.collection.name` | 推奨 | `workflows`, `runs`, `threads` | テーブル / コレクション名 |
| `db.operation.name` | **必須** | `GET`, `PUT`, `SELECT`, `DELETE` | 操作名 |
| `db.query.summary` | 推奨 | `SELECT runs BY workflow_id` | パラメータ除去済みの要約 |
| `db.response.status_code` | 条件必須 | エラーコード | 失敗時のみ |

- **禁止事項**: 生の SQL リテラル値やドキュメント本文（PII 含む）を `db.query.text` に無制限出力しない。

---

### カテゴリ 5：OTel Messaging / Queue（非同期実行・タスクキュー）
- **対象**: Cloud Tasks / Cloud Pub/Sub / AWS SQS / Kafka / ローカル非同期ディスパッチャ。
- **Span 命名規約**: `{messaging.operation.name} {messaging.destination.name}`（例: `publish workflow-runs`, `process workflow-runs`）
- **主要属性**:
  - `messaging.system`: `gcp_cloud_tasks`, `aws_sqs`, `local_async`
  - `messaging.destination.name`: キュー名（例: `workflow-runs`）
  - `messaging.operation.type`: `send`（投入） / `process`（ワーカー実行） / `receive`
  - `messaging.message.id`: タスクID・メッセージID
  - `messaging.message.retry.count`: リトライ回数（無限リトライ検知に重要）
- **非同期トレース連結規約**:
  - キュー投入時（Producer）に現在の `traceparent` をタスクヘッダまたはメタデータへ埋め込み、ワーカー側（Consumer）で復元（または **Span Link** で関連付け）する。これにより「API受付 → キュー滞留時間 → ワーカー実処理」が一気通貫で追える。

---

### カテゴリ 6：OTel Exceptions & Error（エラー・例外標準）
エラーは「原因分類（低カーディナリティ）」と「詳細（高カーディナリティ）」を分離する。

- **属性（メトリクス・Span 共通）**:
  - `error.type`: 低カーディナリティの分類名（例: `ValidationError`, `SandboxTimeoutError`, `RateLimitError`, `AuthError`）
- **例外イベント（Span Event `exception` または ERROR ログ）**:
  - `exception.type`: 例外クラス名（例: `RuntimeError`）
  - `exception.message`: 人間・AIが読んで原因を特定できるメッセージ
  - `exception.stacktrace`: スタックトレース（本番では機密値を含まないことを確認）
  - `exception.escaped`: `true`（未捕捉例外として境界を抜けた場合）

---

### カテゴリ 7：OTel Monitoring（ランタイム・インフラ・SLO 監視）
いわゆる「システム監視（OTel Monitoring）」領域。**Golden Signals（4大黄金指標）** と **ランタイム指標** に整理する。

1. **Four Golden Signals（全サービス必須の監視軸）**
   - **Latency（遅延）**: `http.server.request.duration` / `gen_ai.client.operation.duration` の P50 / P95 / P99
   - **Traffic（トラフィック）**: リクエスト数/秒、ワークフロー起動数/分、MCP ツール呼出数/分
   - **Errors（エラー率）**: 5xx 率、Run 失敗率、Sandbox タイムアウト率、LLM 429 率
   - **Saturation（飽和度）**: CPU使用率、メモリ使用率、同時実行セマフォ使用率（`app.llm.concurrency.in_flight`）、キュー滞留数
2. **ランタイム標準メトリクス**:
   - `process.runtime.cpython.memory` / `process.runtime.cpython.gc_count` / `process.cpu.utilization`
   - `container.memory.usage` / `container.cpu.utilization`（Cloud Run / K8s 等）
3. **SLI / SLO / アラート設計指針**:
   - **アラートは「症状（ユーザー影響）」に対してのみ鳴らす**（例: CPU 80% ではなく「直近5分の API 5xx 率 > 2%」や「日次 LLM コスト > 予算上限」）。
   - **Actionable 原則**: アラート通知には必ず「対象サービス」「エラー種別」「トレース検索リンク」「一次対応 Runbook」を含める。

---

### カテゴリ 8：Client / Browser RUM & Security / Audit（フロントエンド・監査）
1. **Browser / Frontend Observability**:
   - Core Web Vitals（LCP / INP / CLS）と未捕捉 JS エラー（`window.onerror` / `unhandledrejection`）
   - フロントエンドから `fetch` 時に W3C `traceparent` を付与することで、UI 操作 → Backend API → Sandbox まで完全相関可能。
2. **Security & Audit Log（監査ログ）**:
   - 通常のデバッグログと分離し、`event.category = "audit"` を付与して長期保存対象にする。
   - **必須対象**: ログイン成功/失敗、MCP Bearer 認証失敗、ワークフローの削除・ロールバック、シークレット設定変更、サンドボックスの異常終了（タイムアウト/メモリ超過）。
   - **主要属性**: `event.name`（例: `workflow.rollback`）、`user.id`（匿名化または内部UID）、`client.address`、`event.outcome`（`success` | `failure`）。

---

## 3. 構造化ログ（Structured JSON Log）標準仕様

### 3.1 必須 JSON フォーマット（標準出力 `stdout` へ1行1JSON）
アプリケーションはファイルローテーションを自前実装せず、**常に `stdout` へ JSON Lines（NDJSON）で出力**する（Twelve-Factor App 準拠）。

```json
{
  "timestamp": "2026-12-11T01:45:00.123456Z",
  "severity": "INFO",
  "event.name": "workflow.node.completed",
  "message": "Node transform_data succeeded in 184ms",
  "service.name": "workflow-studio-backend",
  "service.version": "0.1.0",
  "deployment.environment.name": "production",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7",
  "trace_flags": "01",
  "attributes": {
    "app.workflow.id": "wf_starter_demo",
    "app.workflow.version": 3,
    "app.run.id": "run_9a8b7c6d",
    "app.node.id": "transform_data",
    "app.node.type": "python",
    "duration_ms": 184
  }
}
```

### 3.2 ログレベル運用規約

| レベル | 定義 | 本番出力 | アラート連動 | 例 |
| :--- | :--- | :--- | :--- | :--- |
| `DEBUG` | 開発時の詳細トレース（変数ダンプ・内部ループ） | **OFF**（一時切替のみ） | なし | テンプレート展開前後の詳細 |
| `INFO` | 正常系の重要マイルストーン（Wide Event / 状態遷移） | **ON** | なし | HTTP完了サマリー、Run開始/完了、バージョン保存 |
| `WARN` | 自動リカバリできた異常・想定内の劣化・クライアント異常 | **ON** | 傾向監視のみ | LLM 429 リトライ、4xx 入力エラー、フォールバック発動 |
| `ERROR` | 該当リクエスト/ジョブが失敗した異常（要調査） | **ON** | **件数/率で通知** | Sandbox異常終了、外部APIタイムアウト、未捕捉例外 |
| `CRITICAL` | サービス全体が継続不能・セキュリティ侵害の疑い | **ON** | **即時通知** | DB接続不能、起動失敗、認証バイパス検知 |

### 3.3 クラウド別フィールドマッピング（GCP / AWS / Azure）

| 概念 | OTel 標準 | **GCP Cloud Logging** | AWS CloudWatch | Azure Monitor |
| :--- | :--- | :--- | :--- | :--- |
| 重要度 | `SeverityText` | `severity` (`INFO`/`ERROR` 等) | JSON内 `level` / `severity` | `SeverityLevel` |
| メッセージ | `Body` | `message` | `message` | `Message` |
| トレース相関 | `TraceId` | `logging.googleapis.com/trace`<br>(`projects/{PROJECT}/traces/{TRACE_ID}`) | `xray_trace_id` / `trace_id` | `OperationId` |
| スパン相関 | `SpanId` | `logging.googleapis.com/spanId` | `span_id` | `OperationParentId` |
| 構造化属性 | `Attributes` | `jsonPayload`（トップレベル展開可） | JSON フィールド | `Properties` |

> **GCP Cloud Run でのベストプラクティス**: `stdout` に `severity`・`logging.googleapis.com/trace`・`logging.googleapis.com/spanId` を含めた JSON を出すだけで、追加エージェントなしで **Cloud Logging と Cloud Trace が自動紐づけ**される（さらに OTel Collector / Telemetry API 経由なら完全にベンダー非依存で送信可能）。

---

## 4. カスタムドメイン属性の命名規約

OTel Semantic Conventions に存在しないアプリ固有の属性は、必ず **`app.<domain>.<snake_case>`** 名前空間に統一する（将来の OTel 標準追加との衝突を防ぐため）。

### 本プロジェクト（Workflow Studio）標準カスタム属性
| 属性名 | 型 | 例 | 適用箇所 |
| :--- | :--- | :--- | :--- |
| `app.workflow.id` | `string` | `wf_starter_demo` | HTTP / Run / Assistant / MCP |
| `app.workflow.version` | `int` | `3` | Run / Rollback / Version保存 |
| `app.run.id` | `string` | `run_01J...` | Async Run / Worker / Node |
| `app.run.dispatch_mode` | `string` | `cloud_tasks` \| `local_async` | Queue投入 |
| `app.node.id` | `string` | `transform_data` | Node実行 Span / Log |
| `app.node.type` | `string` | `http` \| `python` \| `agent` \| `condition` | Node実行（低カーディナリティ・メトリクス可） |
| `app.sandbox.timeout_sec` | `int` | `30` | Python Sandbox |
| `app.sandbox.exit_code` | `int` | `0` | Python Sandbox |
| `app.llm.backend` | `string` | `claude_sdk` \| `openai_compat` \| `mock` | Agent / Assistant |
| `app.gen_ai.cost.usd` | `float` | `0.0042` | Agent / Assistant |

---

## 5. 本番で絶対に守るべき3つのガードレール

### 5.1 セキュリティ・PII マスキング（Redaction）
大前提として **「そもそも機密・プロンプト本文をログに乗せない（Opt-In 原則）」** を徹底したうえで、以下のキー名・パターンは **アプリ側のロガー＆Collector プロセッサの二重で必ず `[REDACTED]` 化** する。
- **禁止キー**: `authorization`, `cookie`, `set-cookie`, `x-api-key`, `api_key`, `password`, `secret`, `token`, `private_key`
- **禁止パターン**: `Bearer [A-Za-z0-9._-]+`, `sk-[A-Za-z0-9]+`, `AIza[A-Za-z0-9_-]+`
- **ワークフローの `{{ secrets.* }}`**: 展開後の値を **絶対にログ・Span・Firestore の `node_states` へ書き出さない**。

#### プロジェクト規模・要件別の4段階マスキング選定指針

| レベル | 手段・代表的なツール | 得意な対象 | メリット / デメリット | 推奨適用フェーズ |
| :--- | :--- | :--- | :--- | :--- |
| **Lv.1 アプリ軽量** | **Pydantic `SecretStr`** ＋ `structlog` 自前プロセッサ（キー名＋正規表現） | APIキー、認証ヘッダ、パスワード、定型トークン | ◎ 超高速・無料・依存ゼロ<br>△ 自然文中の PII は検知不可 | **全プロジェクト必須（Day 1）** |
| **Lv.2 PII 専用ライブラリ** | **Microsoft Presidio** (`presidio-analyzer` / `anonymizer`), `scrubadub` | 自然文中の氏名・メール・電話番号・クレカ番号などの **PII** | ◎ NLP/NER で文脈から検知可能<br>△ 重い（メモリ数百MB＋遅延増）。全ログではなく LLM 入出力境界向き | 一般ユーザー向け AI SaaS |
| **Lv.3 Collector 層** | **OTel Collector の `redaction` / `transform` (OTTL) プロセッサ** | 全サービスの Span / Log 属性の集中制御 | ◎ **許可リスト（allowlist）方式**が可能。多言語サービス混在でも1箇所で漏れなく統制 | **商用・マルチサービス本番（推奨）** |
| **Lv.4 クラウド DLP** | **GCP Sensitive Data Protection (旧 Cloud DLP)** / AWS CloudWatch Logs Data Protection | マイナンバー・クレカ・医療情報など法的リスクの高い PII | ◎ 検知精度・監査証跡が最強<br>△ データ量に応じた従量課金が発生 | エンタープライズ・規制業種 |

- **標準構成**: **Lv.1（アプリ内軽量マスク＋`SecretStr`）** をデフォルトとし、本番・マルチサービス化時に **Lv.3（OTel Collector `redaction`）** で二重防御する。自然文の個人情報を扱う公開 AI SaaS のみ、LLM 入出力境界へ **Lv.2** または **Lv.4** を追加する。

### 5.2 カーディナリティ爆発の防止（メトリクス課金保護）
- **メトリクスのラベル（Attributes）に入れてよいもの**: `http.request.method`, `http.route`, `http.response.status_code`, `gen_ai.request.model`, `gen_ai.provider.name`, `app.node.type`, `error.type`（取り得る値が数十〜数百通り以下）。
- **メトリクスラベルに絶対入れてはいけないもの**: `user_id`, `run_id`, `workflow_id`, `session_id`, `url.full`, `exception.message`（これらは **Traces / Logs のみ** に入れる）。

### 5.3 サンプリング ＆ コスト最適化
- **除外（Drop）**: `/health`, `/metrics`, 静的アセット配信のトレース＆正常ログは原則除外。
- **Tail Sampling（本番推奨）**:
  - エラー発生トレース（5xx / `ERROR` / 失敗 Run）: **100% 保存**
  - スロートレース（例: API > 2s, LLM > 20s）: **100% 保存**
  - 正常リクエスト: **開発・個人利用 100% / 商用高トラフィック時 1〜10%**
- **ログ保持期間（Retention）**:
  - 通常のアプリログ（`DEBUG`/`INFO`）: 7〜30日
  - 監査ログ（`event.category="audit"`）: 90〜365日（別シンク/バケットへ分離）

---

## 6. エンドツーエンド・トレース階層設計例（本プロジェクト）

非同期実行＋隔離サンドボックス＋AIエージェント＋リモート MCP がすべて1本の `trace_id` で繋がる理想形：

```text
Trace ID: 4bf92f3577b34da6a3ce929d0e0e4736
│
├─ [MCP Server] tools/call run_workflow            (mcp.method.name="tools/call", gen_ai.tool.name="run_workflow")
│   ├─ [DB] PUT runs                               (db.system.name="gcp.firestore", db.collection.name="runs")
│   └─ [Messaging] send workflow-runs              (messaging.system="gcp_cloud_tasks", traceparent注入)
│
└─ [Messaging] process workflow-runs               (traceparent復元 / Span Link)
    └─ [GenAI] invoke_workflow wf_starter_demo     (app.workflow.id, app.workflow.version=3, app.run.id)
        ├─ [HTTP Client] GET                       (server.address="jsonplaceholder.typicode.com", status=200)
        ├─ [GenAI] execute_tool python_sandbox     (app.node.id="transform_data", app.node.type="python")
        │   └─ [HTTP Client] POST /execute ──▶ [Sandbox Server] POST /execute (traceparent伝播)
        └─ [GenAI] invoke_agent summarize_agent    (gen_ai.provider.name="anthropic", model="claude-sonnet-5-5")
            └─ [GenAI] chat claude-sonnet-5-5      (input_tokens=420, output_tokens=180, cost_usd=0.003)
```

---

## 7. 推奨技術スタック（ベンダー非依存）

| レイヤー | Python (`uv` / FastAPI) | TypeScript (`Bun` / React) |
| :--- | :--- | :--- |
| **構造化ログ** | `structlog`（JSON出力＋`trace_id`/`span_id` プロセッサ＋マスキング） | ブラウザエラー送信（`fetch` + `traceparent`） |
| **OTel SDK** | `opentelemetry-sdk` + `opentelemetry-exporter-otlp` | `@opentelemetry/sdk-trace-web`（必要時のみ） |
| **自動計装** | `opentelemetry-instrumentation-fastapi` / `httpx` / `logging` | `fetch` / `document-load` |
| **AI/Agent 計装** | PydanticAI ネイティブ OTel 計装 ＋ カスタム `gen_ai.*` Span ラッパ | — |
| **ローカル可視化** | **Aspire Dashboard** または **Grafana LGTM**（Docker 1コンテナで OTLP 受信） | 同左 |
| **本番バックエンド** | GCP Cloud Trace / Cloud Logging / Cloud Monitoring（または Grafana Cloud / Langfuse） | 同左 |

---

## 8. プロジェクト導入チェックリスト（他プロジェクト流用用）

### Phase 1：Day 1（開発初期に必ず入れる）
- [ ] `service.name` / `service.version` / `deployment.environment.name` を環境変数で設定
- [ ] 全ログを `stdout` への JSON Lines（NDJSON）に統一し、`print()` を禁止
- [ ] シークレット／PII マスキングプロセッサをロガーへ組み込み
- [ ] リクエストごとに `trace_id` / `span_id` を生成・伝播し、全ログへ自動付与
- [ ] `/health` エンドポイントをトレース・アクセスログ対象外に設定

### Phase 2：機能開発中（AI・非同期・外部連携）
- [ ] HTTP Server / Client の自動計装（`http.route` テンプレート名を確認）
- [ ] LLM 呼び出しへ `gen_ai.*`（provider, model, input/output tokens, duration, cost）を付与
- [ ] 非同期キュー（Cloud Tasks / SQS 等）の Producer → Consumer で `traceparent` を伝播
- [ ] MCP サーバーへ `mcp.method.name`・`gen_ai.tool.name`・`_meta.traceparent` を計装
- [ ] 1処理完了時に Wide Event（サマリーログ）を出力

### Phase 3：本番リリース前（Monitoring & コスト保護）
- [ ] Golden Signals（Latency / Traffic / Errors / Saturation）＋ 日次 LLM コストのダッシュボード作成
- [ ] アラート設定（5xx 率、Run 失敗率、LLM 429 率、日次コスト上限）
- [ ] メトリクスラベルに高カーディナリティ項目（`user_id`, `run_id` 等）が混入していないか監査
- [ ] GenAI プロンプト本文記録が本番デフォルト OFF になっていることを確認
- [ ] ログ保持期間とサンプリング率（エラー/遅延 100%、正常は適宜間引き）を設定

---

## 9. References（一次情報）

- OpenTelemetry Semantic Conventions (Core): https://opentelemetry.io/docs/specs/semconv/
- OpenTelemetry GenAI & MCP Semantic Conventions: https://github.com/open-telemetry/semantic-conventions-genai
- OpenTelemetry Logs Data Model: https://opentelemetry.io/docs/specs/otel/logs/data-model/
- W3C Trace Context: https://www.w3.org/TR/trace-context/
- Google Cloud Logging Structured Logging & Trace Correlation: https://cloud.google.com/logging/docs/structured-logging
- OTel Collector Redaction Processor: https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/processor/redactionprocessor
- Microsoft Presidio (PII Detection & Anonymization): https://microsoft.github.io/presidio/
- .NET Aspire Dashboard (Standalone OTLP UI): https://learn.microsoft.com/dotnet/aspire/fundamentals/dashboard/standalone
