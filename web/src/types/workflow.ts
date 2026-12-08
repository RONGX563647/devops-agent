export type WorkflowTaskStatus = 'todo' | 'doing' | 'review' | 'done' | 'blocked';
export type WorkflowRunStatus =
  | 'queued'
  | 'running'
  | 'parked'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'interrupted';
export type WorkflowStageStatus =
  | 'queued'
  | 'running'
  | 'parked'
  | 'awaiting_approval'
  | 'succeeded'
  | 'failed'
  | 'skipped';
export type WorkflowEnv = 'test' | 'staging' | 'prod';
export type WorkflowDeployStatus =
  | 'pending'
  | 'approved'
  | 'deploying'
  | 'succeeded'
  | 'failed'
  | 'rolled_back';
export type WorkflowHealthState = 'unknown' | 'passing' | 'failing' | 'skipped';
export type WorkflowApprovalGate = 'pr' | 'test' | 'prod';
export type WorkflowApprovalState = 'pending' | 'approved' | 'rejected' | 'expired';
export type WorkflowArtifactKind = 'task' | 'report' | 'diff' | 'deploy' | 'note' | 'evidence';

export interface WorkflowProject {
  id: string;
  name: string;
  repo: string;
  branch: string;
  owner: string;
  created_at: string;
  updated_at: string;
}

export interface WorkflowService {
  id: string;
  project_id: string;
  name: string;
  image: string;
  ports: number[];
  depends_on: string[];
  health_path: string;
  env: Record<string, string>;
  created_at: string;
  updated_at: string;
}

export interface WorkflowTask {
  id: string;
  workspace_id: string;
  project_id: string;
  title: string;
  description: string;
  status: WorkflowTaskStatus;
  priority: string;
  source: string;
  source_ref: string;
  assignee: string;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRun {
  id: string;
  task_id: string;
  pipeline: string;
  agent_key: string;
  status: WorkflowRunStatus;
  input: string;
  output: string;
  error: string;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
}

export interface WorkflowStage {
  id: string;
  run_id: string;
  seq: number;
  name: string;
  agent_key: string;
  status: WorkflowStageStatus;
  attempt: number;
  input: string;
  output: string;
  started_at: string | null;
  ended_at: string | null;
}

export interface WorkflowArtifact {
  id: string;
  run_id: string;
  stage_id: string;
  kind: WorkflowArtifactKind;
  path: string;
  sha256: string;
  summary: string;
  created_at: string;
}

export interface WorkflowApproval {
  id: string;
  run_id: string;
  stage_id: string;
  gate: WorkflowApprovalGate;
  state: WorkflowApprovalState;
  requested_at: string;
  expires_at: string | null;
  decided_at: string | null;
  decided_by: string;
  note: string;
}

export interface WorkflowDeploy {
  id: string;
  run_id: string;
  project_id: string;
  env: WorkflowEnv;
  status: WorkflowDeployStatus;
  commit: string;
  image: string;
  rollback_point: string;
  rollback_of: string;
  approval_id: string;
  reason: string;
  health_path: string;
  health_state: WorkflowHealthState;
  health_checked_at: string | null;
  created_at: string;
  ended_at: string | null;
}

export interface WorkflowRunDetail {
  run: WorkflowRun;
  stages: WorkflowStage[];
  artifacts: WorkflowArtifact[];
  approvals: WorkflowApproval[];
  deploys: WorkflowDeploy[];
}

export interface WorkflowProbe {
  healthy: boolean;
  status_code: number;
  latency_ms: number;
  url: string;
  detail: string;
}

export interface WorkflowHealthCheck {
  deploy: WorkflowDeploy;
  probe: WorkflowProbe;
  health_state: WorkflowHealthState;
  evidence_id: string;
  diagnosis_id: string;
  suggestion: string;
}

export interface WorkflowDeployDraft {
  run_id: string;
  env: WorkflowEnv;
  commit: string;
  image: string;
  project_id?: string;
  reason?: string;
  health_path?: string;
}
