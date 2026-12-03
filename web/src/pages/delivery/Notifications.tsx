/** 通知：飞书异常即时推送 + 每日 09:00 汇总；同类消息 10 分钟去重。 */
import { useState } from 'react';
import { toast } from '../../components/Toast';
import { DeliveryShell } from './DeliveryShell';

interface Rule {
  key: string;
  name: string;
  timing: string;
  content: string;
  enabled: boolean;
  last: string;
  high?: boolean;
}

const INITIAL_RULES: Rule[] = [
  {
    key: 'deploy_failed',
    name: '部署失败',
    timing: '即时',
    content: '项目 / 环境 / 失败阶段 / 原因摘要 / 日志链接',
    enabled: true,
    last: '38 分钟前 · dep-1045',
  },
  {
    key: 'auto_rollback',
    name: '自动回滚',
    timing: '即时',
    content: '回滚原因 / 当前生效版本 / 失败版本',
    enabled: true,
    last: '5 小时前 · dep-1044',
  },
  {
    key: 'probe',
    name: '探活异常',
    timing: '即时',
    content: '服务名 / 连续失败次数 / 最近响应码',
    enabled: true,
    last: '10 分钟前 · order-service worker',
  },
  {
    key: 'rollback_failed',
    name: '回滚失败',
    timing: '即时 · 高优',
    content: '高优标记 + 逃生手册链接',
    enabled: true,
    last: '还没有发生',
    high: true,
  },
  {
    key: 'daily',
    name: '每日汇总',
    timing: '每天 09:00',
    content: '前一天的部署次数、成功 / 失败 / 自动回滚、平均耗时、失败列表',
    enabled: true,
    last: '今天 09:00 · 已发送',
  },
];

const RECENT = [
  { at: '10 分钟前', kind: '探活异常', text: 'order-service · worker 连续 3 次 503', tone: 'warn' },
  { at: '38 分钟前', kind: '部署失败', text: 'devops-agent · test · 构建失败（agentscope 2.9.1）', tone: 'danger' },
  { at: '5 小时前', kind: '自动回滚', text: 'order-service · test 已回到 b3c4d5e 之前版本', tone: 'warn' },
  { at: '今天 09:00', kind: '每日汇总', text: '昨日 8 次部署 · 6 成功 · 1 失败 · 1 自动回滚', tone: 'ok' },
];

export function Notifications() {
  const [rules, setRules] = useState(INITIAL_RULES);

  function toggle(key: string) {
    setRules((prev) =>
      prev.map((item) => (item.key === key ? { ...item, enabled: !item.enabled } : item)),
    );
  }

  return (
    <DeliveryShell
      title="通知"
      subtitle="异常即时、成功不发；日报失败不影响部署链路，只在平台内提示"
      context={false}
      actions={
        <button
          type="button"
          className="d-btn is-primary"
          onClick={() => toast('演示：已向飞书发送一条测试消息')}
        >
          发送测试消息
        </button>
      }
    >
      <div className="delivery-assistant-grid">
        <section className="delivery-panel">
          <h2>飞书通道</h2>
          <div className="delivery-kv">
            <div>
              <span>Webhook</span>
              <span className="mono">••••••••（已配置）</span>
            </div>
            <div>
              <span>状态</span>
              <span className="delivery-badge is-ok">可用</span>
            </div>
            <div>
              <span>日报时间</span>
              <span>每天 09:00</span>
            </div>
            <div>
              <span>去重</span>
              <span>同一部署单同类消息 10 分钟内只发一次</span>
            </div>
          </div>
          <p className="deliver-muted">
            Webhook 存在密钥保险箱里，界面只显示掩码；日志不会输出 token。
          </p>
        </section>

        <section className="delivery-panel">
          <h2>最近通知</h2>
          <ul className="deliver-recent">
            {RECENT.map((item) => (
              <li key={`${item.at}-${item.kind}`}>
                <span className={`delivery-badge is-${item.tone}`}>{item.kind}</span>
                <span>{item.text}</span>
                <span className="deliver-muted deliver-push">{item.at}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <h3 className="deliver-section-title">通知规则</h3>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="通知规则">
        <table className="data-table">
          <thead>
            <tr>
              <th>类型</th>
              <th>时机</th>
              <th>内容</th>
              <th>状态</th>
              <th>上次发送</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rules.map((rule) => (
              <tr key={rule.key}>
                <th scope="row">
                  {rule.name}
                  {rule.high && <span className="delivery-badge is-danger">高优</span>}
                </th>
                <td>{rule.timing}</td>
                <td>{rule.content}</td>
                <td>
                  <span className={`delivery-badge is-${rule.enabled ? 'ok' : 'muted'}`}>
                    {rule.enabled ? '已开启' : '已关闭'}
                  </span>
                </td>
                <td className="deliver-muted">{rule.last}</td>
                <td>
                  <button type="button" className="d-btn is-sm" onClick={() => toggle(rule.key)}>
                    {rule.enabled ? '关闭' : '开启'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </DeliveryShell>
  );
}
