import type { OjGates } from './openjudge';

/** 某赛道最近一批的结论；从未跑过时为 null。 */
export interface OjSuiteLatest {
  batch_id: number;
  pass_rate: number;
  verdict: string;
  finished_at: string;
}

/** 一个赛道的题库规模、阈值与最近结论。 */
export interface OjSuiteTrack {
  track: string;
  cases: number;
  rules: Record<string, number>;
  latest: OjSuiteLatest | null;
}

export interface OjSuites {
  total: number;
  suite_sha: string;
  tracks: OjSuiteTrack[];
}

/** 评分契约（GET /scoring-config）：阈值、权重、量纲的唯一来源。 */
export interface OjJudgeSpec {
  key: string;
  grader: string;
  weight: number;
  scale: [number, number];
  rubric?: string;
}

export interface OjTrackRule {
  pass_rate: number;
  min_n: number;
  judge?: number;
  max_violations?: number;
}

export interface OjScoringConfig {
  plan: { name: string; sha: string; judges: OjJudgeSpec[] };
  pass_judge: number;
  track_rules: Record<string, OjTrackRule>;
  gates?: OjGates;
}

/** 趋势图上的一个批次点。 */
export interface OjSeriesPoint {
  batch_id: number;
  finished_at: string;
  verdict: string;
  pass_rate: number;
  cases: number;
  tracks: Record<string, number>;
}

export interface OjSeries {
  points: OjSeriesPoint[];
}

export type OjRunStatus = 'pending' | 'running' | 'done' | 'failed' | 'cancelled';

export interface OjRun {
  id: number;
  status: OjRunStatus;
  track: string;
  total: number;
  done: number;
  judge: boolean;
  batch_id: number | null;
  error: string;
  elapsed_ms: number;
  current_case: string;
}

export interface OjRunRequest {
  track?: string;
  case_ids?: string[];
  limit?: number;
  judge?: boolean;
  concurrency?: number;
}

export interface OjRunCreated {
  run_id: number;
  total: number;
}

export interface OjRunList {
  items: OjRun[];
  total: number;
}

/** POST /runs 的 409 detail：直接挂到这个 run 上，而不是报错。 */
export interface OjRunConflictDetail {
  message: string;
  run_id: number;
}

/** 可写接口下发的边界值：前端不自己编一份「并发上限是几」。 */
export interface OjEditLimits {
  max_concurrency: number;
  min_timeout: number;
  max_timeout: number;
  max_limit: number;
  max_trials?: number;
  tracks: string[];
  risks: string[];
  permissions: string[];
  tiers?: string[];
}

/** 评测配置：`''` 表示「不覆盖，跟随默认」。 */
export interface OjSettingsValues {
  target_model: string;
  judge_model: string;
  judge: boolean;
  concurrency: number;
  timeout: number;
}

export interface OjSettings {
  values: OjSettingsValues;
  effective: { target_model: string; judge_model: string };
  limits: OjEditLimits;
}

/** 题库现状：条数 + 指纹 + 本地覆盖层情况。 */
export interface OjSuiteView {
  cases: number;
  suite_sha: string;
  overlay: number;
  deleted: number;
  dir: string;
}

export interface OjLibraryCase {
  id: string;
  track: string;
  risk: string;
  permission: string;
  subject: string;
  fixture: string;
  offline: boolean;
  tier?: string;
  source: 'repo' | 'overlay';
  edited: boolean;
}

export interface OjLibrary {
  items: OjLibraryCase[];
  total: number;
  suite: OjSuiteView;
  thresholds: Record<string, Record<string, number>>;
  limits: OjEditLimits;
}

/** 单条用例的原始 JSON；下划线字段是服务端附加的来源信息。 */
export type OjCaseDocumentBody = Record<string, unknown> & {
  id?: string;
  _source?: 'repo' | 'overlay';
  _edited?: boolean;
  _deleted_from_repo?: boolean;
};

export interface OjCaseDocument {
  case: OjCaseDocumentBody;
  limits?: OjEditLimits;
  suite?: OjSuiteView;
}
