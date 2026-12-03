/** 交付控制台的数据模型：字段按 PRD v4.2 §3 的四级模型与状态机构造。
 *
 * 后端 `/api/delivery/*` 尚未实现，本轮先用示例数据把前端做完整；
 * 类型与 PRD 对齐，接口接入时只替换数据来源。
 */

export type EnvName = 'test' | 'prod';

export type DeployState =
  | 'queued'
  | 'awaiting_confirm'
  | 'building'
  | 'deploying'
  | 'verifying'
  | 'succeeded'
  | 'failed'
  | 'rolling_back'
  | 'rolled_back'
  | 'cancelled';

export type TriggerKind = 'feature' | 'main' | 'tag' | 'manual';

export type ContainerState = 'running' | 'restarting' | 'unhealthy' | 'exited';

export type TaskStatus = 'todo' | 'doing' | 'review' | 'done';
export type Priority = 'P0' | 'P1' | 'P2' | 'P3';
export type ActorType = 'human' | 'agent';
export type TaskSource = 'manual' | 'agent_test' | 'agent_pm' | 'import';

export interface Service {
  name: string;
  image: string;
  ports: number[];
  dependsOn: string[];
  healthPath: string;
  resources?: string;
}

export interface EnvVar {
  key: string;
  value: string;
  source: 'repo' | 'platform';
  /** 平台覆盖时保留仓库原值，界面标「已覆盖」。 */
  repoValue?: string;
}

export interface Environment {
  name: EnvName;
  domain: string;
  runtime: 'docker-compose';
  variables: EnvVar[];
}

export interface Project {
  id: string;
  name: string;
  repo: string;
  branch: string;
  owner: string;
  services: Service[];
  environments: Environment[];
}

export interface ConfigSnapshot {
  repoServices: string[];
  overrides: { key: string; value: string; repoValue: string }[];
  hash: string;
}

export interface VerifyResult {
  ok: boolean;
  attempts: number;
  statusCode?: number;
  note: string;
}

export interface Deployment {
  id: string;
  projectId: string;
  projectName: string;
  env: EnvName;
  state: DeployState;
  trigger: TriggerKind;
  version: string;
  commit: string;
  tag?: string;
  message: string;
  operator: string;
  createdAt: string;
  startedAt?: string;
  finishedAt?: string;
  durationSec?: number;
  interruptSec?: number;
  image: string;
  digest: string;
  buildLog: string;
  verify: VerifyResult;
  snapshot: ConfigSnapshot;
  tasks: string[];
  rollbackOf?: string;
}

export interface Container {
  id: string;
  projectId: string;
  projectName: string;
  env: EnvName;
  service: string;
  state: ContainerState;
  image: string;
  sha: string;
  startedAt: string;
  restarts: number;
  cpu: string;
  memory: string;
  ports: number[];
  healthPath: string;
  healthNote: string;
}

export interface Task {
  id: string;
  projectId: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: Priority;
  assignee: string;
  assigneeType: ActorType;
  createdByType: ActorType;
  createdById: string;
  source: TaskSource;
  sourceRef?: string;
  branch?: string;
  commit?: string;
  deployments: string[];
  evidence?: string;
  due?: string;
  createdAt: string;
}

export interface AgentRole {
  key: 'product' | 'test' | 'ops' | 'dev' | 'review';
  name: string;
  phase: 'M3' | 'M4';
  status: 'idle' | 'running' | 'waiting';
  input: string;
  output: string;
  lastRun: string;
}

export interface DeliveryState {
  projects: Project[];
  deployments: Deployment[];
  containers: Container[];
  tasks: Task[];
  roles: AgentRole[];
}

export interface TaskDraft {
  title: string;
  description: string;
  priority: Priority;
}
