/** Agent 编队（M3 / M4）：五个角色、输入输出与三条交接契约。 */
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';

const CONTRACTS = [
  {
    title: '只传产物，不传对话',
    body: '产品 Agent 交任务单，测试 Agent 交报告，开发 Agent 交 diff；下游只读产物，不读上游思考过程。',
  },
  {
    title: '产物必须可机器校验',
    body: '任务单有验收标准，测试报告有失败用例与日志，diff 有改动文件与影响面；没有这些字段就不交接。',
  },
  {
    title: '争议升级给人',
    body: '测试说没修好、开发说修好了，不允许两个 Agent 互相说服；直接挂 CONFLICT 等人判。',
  },
];

export function Team() {
  const ctx = useDeliveryContext();

  return (
    <DeliveryShell
      title="编队"
      subtitle="M3 先上测试与运维（不改代码），M4 再上开发与评审；角色之间只交接可校验的产物"
      context={false}
    >
      <div className="role-grid">
        {ctx.data.roles.map((role) => (
          <article key={role.key} className={`role-card${role.phase === 'M4' ? ' is-planned' : ''}`}>
            <header className="role-card-head">
              <h3>{role.name}</h3>
              <span className={`delivery-chip${role.phase === 'M4' ? '' : ' is-info'}`}>{role.phase}</span>
            </header>
            <span
              className={`delivery-badge is-${role.status === 'running' ? 'info' : role.status === 'waiting' ? 'warn' : 'muted'}`}
            >
              {role.status === 'running' ? '执行中' : role.status === 'waiting' ? '等待确认' : '空闲'}
            </span>
            <dl className="role-card-body">
              <div>
                <dt>输入</dt>
                <dd>{role.input}</dd>
              </div>
              <div>
                <dt>产出</dt>
                <dd>{role.output}</dd>
              </div>
            </dl>
            <footer className="role-card-foot">{role.lastRun}</footer>
          </article>
        ))}
      </div>

      <h3 className="deliver-section-title">交接契约</h3>
      <div className="deliver-contracts">
        {CONTRACTS.map((item, index) => (
          <article key={item.title} className="deliver-contract">
            <span className="deliver-contract-index mono">0{index + 1}</span>
            <h4>{item.title}</h4>
            <p>{item.body}</p>
          </article>
        ))}
      </div>

      <h3 className="deliver-section-title">当前流水线</h3>
      <ol className="delivery-pipeline" aria-label="编队流水线">
        <li>
          <strong>产品 Agent</strong>
          <span>飞书文档 → 任务草稿 → 人确认建单</span>
        </li>
        <li>
          <strong>测试 Agent</strong>
          <span>手动跑 test → 失败用例 → 自动建单</span>
        </li>
        <li>
          <strong>运维 Agent</strong>
          <span>告警 / 探活异常 → 诊断与建议动作 → 人确认</span>
        </li>
        <li className="is-planned">
          <strong>开发 Agent · M4</strong>
          <span>任务单 + 仓库 → 代码改动 + PR</span>
        </li>
        <li className="is-planned">
          <strong>评审 Agent · M4</strong>
          <span>待评审 diff → 评审意见 + 是否放行</span>
        </li>
      </ol>

      <div className="deliver-conflict">
        <span className="delivery-badge is-danger">CONFLICT</span>
        <p>
          示例：测试 Agent 判定「未修复」，开发 Agent 提交了新 diff。两边不再互评，直接升级给人；
          人可以选择重跑测试、打回开发，或放行并记录例外。
        </p>
      </div>
    </DeliveryShell>
  );
}
