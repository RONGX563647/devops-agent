import type { AgentRole } from './types';

export const teamRoles: AgentRole[] = [
  { key: 'product', name: '产品 Agent', status: 'idle', input: '飞书需求文档链接', output: '任务草稿（标题 / 验收标准 / 优先级）', lastRun: '草稿批量建单已接接口' },
  { key: 'test', name: '测试 Agent', status: 'idle', input: '手动点「跑一轮」', output: '失败用例 + 自动建单', lastRun: '手动巡检已接接口' },
  { key: 'ops', name: '运维 Agent', status: 'idle', input: '告警、探活异常、部署失败', output: '诊断结论 + 建议动作', lastRun: '探活闭环已上线' },
  { key: 'dev', name: '开发 Agent', status: 'idle', input: '指派任务 + 仓库', output: '代码改动 + PR 描述', lastRun: '随 run 执行' },
  { key: 'review', name: '评审 Agent', status: 'idle', input: '待评审 diff', output: '评审意见 + 是否放行', lastRun: '随 run 执行' },
];
