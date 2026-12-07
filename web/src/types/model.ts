/** 模型参数（SPEC-0001）：与后端 Pydantic 响应对齐的前端类型。 */

/** 一个参数值是从哪一层来的：会话覆盖 > 部署默认 > yaml > 环境变量 > 框架默认。 */
export type ModelSource =
  | 'session'
  | 'stored'
  | 'yaml'
  | 'env'
  | 'framework-default'
  | 'calibrated'
  | 'discovered'
  | 'card'
  | (string & {});

/** 生效参数集：键与后端 `effective` 一一对应。 */
export interface ModelValues {
  provider: string;
  model: string;
  context_size: number;
  context_auto: boolean;
  temperature: number | null;
  max_tokens: number | null;
  top_p: number | null;
  reasoning_effort: string | null;
  thinking_enable: boolean | null;
  parallel_tool_calls: boolean;
  max_iters: number;
  model_max_retries: number;
  agent_max_retries: number;
  trigger_ratio: number;
  reserve_ratio: number;
  context_buffer_ratio: number;
}

/** 一层的参数覆盖：`null` = 删掉本层的覆盖、回落下层（与后端 apply_patch 同义）。 */
export type ModelPatch = { [K in keyof ModelValues]?: ModelValues[K] | null };

/** 一个字段的取值区间：滑杆上下限与越界提示都来自它，前端不自己写死数字。 */
export interface ModelBound {
  kind: 'int' | 'float' | 'str' | 'bool' | 'enum';
  nullable: boolean;
  min?: number;
  max?: number;
  step?: number;
  choices?: string[];
}

/** 后端算好的推算值：前端不再乘一遍，口径只能有一处。 */
export interface ModelDerived {
  compression_threshold: number;
  worst_case_attempts: number;
  context_uncalibrated: boolean;
  context_source?: string;
  context_card_may_be_stale?: boolean;
}

/** 模型名与内置卡的匹配方式：`none` 表示没匹配上，窗口按未校准处理。 */
export type MatchKind = 'exact' | 'prefix' | 'normalized' | 'none';

/** 当前模型的能力从哪来（`GET /api/model-config` 的 `catalog.current`）。 */
export interface CatalogCurrent {
  matched_by: MatchKind | string;
  context_source: string;
  card_may_be_stale: boolean;
  status: string;
  deprecated_at: string | null;
  label: string;
}

/** `catalog` 段：这个模型的能力是从哪个网关的哪张卡查出来的。 */
export interface CatalogBlock {
  providers_configured: number;
  provider: string;
  current: CatalogCurrent;
}

/** `GET /api/providers` 的一项：脱敏后的网关。只有 host 与 key 指纹，没有 key。 */
export interface ProviderInfo {
  id: string;
  kind: string;
  label: string;
  base_url_host: string;
  discover: 'models' | 'manual' | 'off';
  has_key: boolean;
  key_fingerprint: string;
  models: number;
  last_check: { at: string; code: string } | null;
}

/** 一种可用的协议。 */
export interface CatalogKind {
  kind: string;
  family: string;
}

/** `GET /api/providers` 的响应。 */
export interface ProvidersPayload {
  default: string;
  anonymous: boolean;
  enabled: boolean;
  items: ProviderInfo[];
  kinds: CatalogKind[];
}

/** `GET /api/providers/{id}/models` 的一项。 */
export interface ProviderModel {
  id: string;
  label: string;
  created_at: string | null;
  context_size: number | null;
  output_size: number | null;
  input_types: string[];
  status: string;
  origin: string;
  matched_by?: MatchKind | string;
}

/** `GET /api/providers/{id}/models` 的响应。失败也是 200：`code` 说明原因。 */
export interface ProviderModels {
  provider: string;
  fetched_at: string;
  stale: boolean;
  code: string;
  http_status: number | null;
  total: number;
  items: ProviderModel[];
}

/** `GET /api/providers/{id}/models/{model}` 的响应：单模型能力卡。 */
export interface ModelCapability {
  provider: string;
  model: string;
  capability: {
    context_size: number;
    output_size: number | null;
    input_types: string[];
    output_types: string[];
    status: string;
    label: string;
    parameter_schema: Record<string, unknown>;
    deprecated_at: string;
  };
  sources: Record<string, string>;
  matched_by: MatchKind | string;
  matched_card: string | null;
}

/** GET|PATCH /api/model-config 的响应。 */
export interface ModelConfig {
  effective: ModelValues;
  sources: Record<string, ModelSource>;
  bounds: Record<string, ModelBound>;
  editable: string[];
  readonly: Record<string, string>;
  derived: ModelDerived;
  warnings: string[];
  version: number;
  file_path?: string;
  overrides?: Partial<ModelValues>;
  affected?: { applied: number; deferred: number };
  catalog?: CatalogBlock;
}

/** 一层参数：`writable=false` 的层只能改文件或环境变量。 */
export interface ModelLayer {
  id: 'session' | 'file' | 'stored' | 'base';
  label: string;
  writable: boolean;
  path?: string;
  values: Partial<ModelValues>;
}

/** GET /api/model-config/layers 的响应：每一层各自写了什么。 */
export interface ModelLayers {
  version: number;
  file_path: string;
  layers: ModelLayer[];
  effective: ModelValues;
  sources: Record<string, ModelSource>;
}

/** 会话级改动的响应：applied=false 表示没有活跃实例，下一轮才装配。 */
export interface SessionModelConfig extends ModelConfig {
  overrides: Partial<ModelValues>;
  applied?: boolean;
  effective_from?: string;
}

/** `GET /api/providers` 的响应里新增的内容版本：写网关时原样带回做乐观锁。 */
export interface ProvidersPayloadVersioned extends ProvidersPayload {
  version: string;
}

/** 网关编辑表单的一份完整配置（`GET /api/providers/{id}/draft`）。 */
export interface ProviderDraft {
  id: string;
  kind: string;
  label: string;
  base_url: string;
  api_key_ref: string;
  api_key_source?: string;
  discover: 'models' | 'manual' | 'off' | string;
}

/** `POST /api/providers/probe`：保存前的草稿探活，不落任何盘。 */
export interface ProviderProbeResult {
  code: string;
  http_status: number | null;
  latency_ms: number;
  total: number;
  sample: string[];
}

/** `GET /api/models` 的一项：跨网关后的模型。 */
export interface AggregatedModel {
  provider: string;
  provider_label: string;
  model: string;
  label: string;
  context: number | null;
  status: string;
  capabilities: string[];
  source: string;
}

/** 聚合响应里的逐网关状态：`code !== 'ok'` 时组头要说明原因。 */
export interface AggregateProvider {
  id: string;
  label: string;
  code: string;
  total: number;
  stale: boolean;
  missing_key: boolean;
}

export interface ModelsAggregate {
  items: AggregatedModel[];
  providers: AggregateProvider[];
  default: { provider: string; model: string };
  truncated: boolean;
}

/** 字段级错误：预览用 200 回，前端按 `field` 高亮那一行。 */
export interface ModelPreviewError {
  field: string;
  reason: string;
}

/** `POST /api/model-config/preview`：草稿的生效值 + 派生值 + 字段级错误。 */
export interface ModelPreview extends ModelConfig {
  errors: ModelPreviewError[];
}

/** `POST /api/providers/{id}/check`：探活结果，不写文件。 */
export interface ProviderCheck {
  id: string;
  code: string;
  http_status: number | null;
  total: number;
  latency_ms: number;
}
