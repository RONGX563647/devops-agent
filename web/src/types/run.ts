import type { AwaitingState, PendingCall } from './permission';

export interface Run {
  id: number;
  session_id: string;
  domain: string;
  status: 'running' | 'success' | 'failed';
  input: string;
  output: string;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  model: string;
  total_tokens: number;
  health_score: number | null;
  input_tokens: number;
  output_tokens: number;
  cache_input_tokens?: number;
  cache_creation_input_tokens?: number;
  permission?: string;
  work_ms?: number;
  wall_ms?: number;
  model_params?: string;
  web_access?: string;
  error?: string;
}

export interface RunList {
  items: Run[];
  total: number;
  limit: number;
  offset: number;
}

export interface Span {
  id: number;
  run_id: number;
  type: 'model' | 'tool' | 'memory' | 'permission';
  name: string;
  start_offset_ms: number;
  duration_ms: number | null;
  input: string;
  output: string;
  tokens: number;
  status: 'ok' | 'error';
  error: string | null;
  input_tokens?: number;
  output_tokens?: number;
  cache_input_tokens?: number;
  cache_creation_input_tokens?: number;
  ttft_ms?: number;
  seq?: number;
  parent_id?: number | null;
}

/** SSE 流式事件（与后端 event_to_dict + RUN_DONE/RUN_ERROR 对齐）。 */
export interface StreamEvent {
  type: string;
  created_at?: string;
  session_id?: string;
  reply_id?: string;
  block_id?: string;
  delta?: string;
  name?: string;
  model_name?: string;
  tool_call_name?: string;
  tool_call_id?: string;
  state?: string;
  hint?: string;
  source?: string;
  input_tokens?: number;
  output_tokens?: number;
  cache_input_tokens?: number;
  cache_creation_tokens?: number;
  finished_reason?: string;
  error?: string;
  run_id?: number;
  text?: string;
  stage?: string;
  stage_label?: string;
  summary?: string;
  before?: number;
  after?: number;
  items?: number;
  ms?: number;
  changed?: boolean;
  failed?: number;
  detail?: string;
  degraded?: number;
  tool_calls?: PendingCall[];
  expires_at?: string | null;
  threshold?: number;
  context_size?: number;
  trigger_ratio?: number;
  before_tokens?: number;
  after_tokens?: number;
  compressed?: boolean;
  summary_chars?: number;
  layer?: string;
  reason?: string;
  memory?: Record<string, unknown>;
  hits?: number;
  ids?: number[];
  scores?: number[];
  injected_chars?: number;
  dropped_tool_results?: number;
  dropped_turns?: number;
  deduped_reads?: number;
  reclaimed_chars?: number;
  version?: number;
  stored?: boolean;
  deduped?: boolean;
  budget?: number;
  latency_ms?: number;
  zones?: Record<string, unknown>;
  estimated?: boolean;
}

/** 过程步骤的类别——每类在 UI 上有不同视觉标注。 */
export type ProcessKind =
  | 'lifecycle'
  | 'model'
  | 'text'
  | 'thinking'
  | 'tool'
  | 'control'
  | 'error'
  | 'parse'
  | 'memory';

/** 输入解析的一个阶段：与后端 INPUT_PARSE_STAGE 事件字段一一对应。 */
export interface ParseStage {
  stage: string;
  label: string;
  status: 'ok' | 'skip' | 'error';
  summary: string;
  before: number;
  after: number;
  items: number;
  ms: number;
  detail: string;
  changed: boolean;
  failed: number;
}

/** 一次上下文压缩记录：START/END 配对后落到这里。 */
export interface CompressionRecord {
  id: string;
  before: number;
  after: number | null;
  threshold: number;
  state: 'running' | 'done' | 'skipped';
  summaryChars: number;
  at: string;
  endedAt: string | null;
}

/** 一条过程步骤：由若干同类事件流聚合成，携带展示所需的标注与状态。 */
export interface ProcessEntry {
  id: string;
  kind: ProcessKind;
  label: string;
  detail: string;
  state: 'running' | 'success' | 'error';
  toolCallId?: string;
  at?: string;
  endedAt?: string | null;
  args?: string;
  result?: string;
  toolName?: string;
  tokensIn?: number;
  tokensOut?: number;
  cacheTokens?: number;
  replyId?: string;
  callIndex?: number;
  parseStages?: ParseStage[];
}

/** 一份上传附件：服务端返回元信息，正文留在服务端由解析管线取用。 */
export interface Attachment {
  id: string;
  name: string;
  size: number;
  suffix: string;
  chars: number;
  truncated: boolean;
  status: 'ok' | 'error' | 'uploading';
  problem?: string;
  preview?: string;
}

/** 输入框里的一份待发送附件：带上本地主键，避免同名文件互相覆盖。 */
export interface PendingAttachment extends Attachment {
  key: string;
}

/** 一轮的网络获取决策：`net` 是否授予检索，`fallback` 是缺口说明。 */
export interface WebAccessInfo {
  net: boolean | null;
  fallback: string;
  prefetch: string;
}

/** 一条会话消息：用户消息或一轮助手回答（助手消息携带该轮过程步骤）。 */
export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  at: string;
  steps: ProcessEntry[];
  attachments?: Attachment[];
  awaiting?: AwaitingState;
  error?: string;
  pending?: boolean;
  stopped?: boolean;
  modelName?: string;
  inputTokens?: number;
  outputTokens?: number;
  cacheInputTokens?: number;
  runId?: number | null;
  endedAt?: string | null;
  webAccess?: WebAccessInfo;
}

/** 工具调用的 diff：Edit / Write 的旧串与新串按行拆开。 */
export interface TraceDiff {
  oldLines: string[];
  newLines: string[];
}

/** 步骤计时：三个视图共用这一份，禁止在组件里另算时长。 */
export interface TraceTiming {
  start: number;
  end: number;
  durationMs: number;
  source: 'measured' | 'derived' | 'estimated';
}

/** 轨迹步骤：由消息与过程步骤派生的只读视图。 */
export interface TraceStep {
  id: string;
  kind: 'text' | 'tool' | 'error' | 'parse' | 'model' | 'memory';
  layer: 'model' | 'tool' | 'input' | 'control' | 'memory';
  index: number;
  title: string;
  text: string;
  at: number;
  timing: TraceTiming;
  durationMs: number;
  measured: boolean;
  share: number;
  synthetic?: boolean;
  status?: ProcessEntry['state'];
  toolCallId?: string;
  toolName?: string;
  args?: string;
  result?: string;
  argsSummary?: string;
  resultSummary?: string;
  diff?: TraceDiff;
  stages?: ParseStage[];
  tokensIn?: number;
  tokensOut?: number;
  cacheTokens?: number;
}

/** 泳道段：某条资源泳道上的一段占用。 */
export interface TraceSpan {
  id: string;
  lane: 'model' | 'tool' | 'memory';
  start: number;
  end: number;
  status: 'ok' | 'error' | 'running';
  label: string;
  stepId: string;
}

/** 三条泳道的占用区间。只画真实占用的时间，空隙就留白，不造「等待」块。 */
export interface TraceLanes {
  model: TraceSpan[];
  tool: TraceSpan[];
  memory: TraceSpan[];
}

/** 一组聚合指标：顶部状态栏与空态提示共用。 */
export interface TraceStats {
  totalMs: number;
  measuredMs: number;
  wallMs: number;
  turns: number;
  steps: number;
  tools: number;
  errors: number;
  modelCalls: number;
  tokensIn: number;
  tokensOut: number;
  cacheTokens: number;
  tokPerSec: number | null;
  cacheRate: number | null;
  firstCallRate: number | null;
}

/** 一次运行落库的解析阶段（GET /api/runs/{id}/input-stages）。 */
export interface InputStage {
  seq: number;
  stage: string;
  label: string;
  status: 'ok' | 'skip' | 'error';
  changed: boolean;
  summary: string;
  before: number;
  after: number;
  items: number;
  duration_ms: number;
  detail: string;
  failed: number;
}

/** 轨迹轮次：一条用户输入到其后的助手产出。 */
export interface TraceTurn {
  id: string;
  index: number;
  question: string;
  userText: string;
  at: number;
  startedAt: number;
  endedAt: number;
  steps: number;
  tools: number;
  failed: boolean;
  items: TraceStep[];
  measuredMs: number;
  wallMs: number;
  parse?: { refs: number; redactions: number; degraded: number; attachments: number };
  attachments?: number;
  spans: TraceSpan[];
  tokens: { in: number; out: number; cache: number };
  errorCount: number;
  repeatOf?: number;
  firstCall?: { in: number; cache?: number };
  webAccess?: WebAccessInfo;
}
