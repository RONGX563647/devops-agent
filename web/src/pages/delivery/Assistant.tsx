/** 助手入口：全局对话 + 当前项目 / 环境上下文。
 *
 * 真实对话仍在工作台（同一套会话与工具链）；这里负责带上上下文、
 * 给出四个只读/动作入口，并把问题预填进输入框。
 */
import { Link } from 'react-router-dom';
import { formatAgo } from '../../workspace/time';
import { DeployBadge, ContainerBadge } from './components/StatusBadge';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';

export function Assistant() {
  const ctx = useDeliveryContext();
  const project = ctx.project;
  const latest = ctx.data.deployments.find(
    (item) => item.projectId === ctx.projectId && item.env === ctx.env,
  );
  const containers = ctx.data.containers.filter(
    (item) => item.projectId === ctx.projectId && item.env === ctx.env,
  );
  const problems = containers.filter((item) => item.state !== 'running');
  const pendingConfirm = ctx.data.deployments.find(
    (item) => item.projectId === ctx.projectId && item.env === 'prod' && item.state === 'awaiting_confirm',
  );
  const openTasks = ctx.data.tasks.filter(
    (task) => task.projectId === ctx.projectId && task.status !== 'done',
  );
  const name = project?.name ?? '当前项目';

  const asks = [
    {
      title: '查部署',
      question: `项目 ${name} 在 ${ctx.env} 环境最近一次部署是什么状态？如果失败，结合构建日志和探活结果说明原因。`,
    },
    {
      title: '查容器与日志',
      question: `项目 ${name} 的 ${ctx.env} 环境有哪些容器不健康？给我最近的日志片段和重启次数。`,
    },
    {
      title: '解释失败',
      question: `解释 ${name} 在 ${ctx.env} 最近一次失败的大概率原因，列出你查过的证据与下一步建议；证据不足就直说。`,
    },
    {
      title: '执行动作',
      question: `请重启 ${name} 在 ${ctx.env} 环境里异常的容器。先说判断、依据和将执行的动作；prod 需要我确认。`,
    },
  ];

  return (
    <DeliveryShell
      title="助手"
      subtitle="全局对话，自动带上当前项目与环境上下文；动作走平台 API，test 直执、prod 确认"
    >
      <div className="delivery-assistant-grid">
        <section className="delivery-panel">
          <h2>当前上下文</h2>
          <div className="delivery-kv">
            <div>
              <span>项目</span>
              <span>{name}</span>
            </div>
            <div>
              <span>环境</span>
              <span>
                {ctx.env} · {project?.environments.find((item) => item.name === ctx.env)?.domain}
              </span>
            </div>
            <div>
              <span>最近部署</span>
              <span>
                {latest ? (
                  <>
                    {latest.id} <DeployBadge state={latest.state} /> {formatAgo(latest.createdAt)}
                  </>
                ) : (
                  '暂无记录'
                )}
              </span>
            </div>
            <div>
              <span>异常容器</span>
              <span>
                {problems.length > 0 ? (
                  problems.map((item) => (
                    <span key={item.id} className="delivery-inline-badge">
                      {item.service} <ContainerBadge state={item.state} />
                    </span>
                  ))
                ) : (
                  '全部运行中'
                )}
              </span>
            </div>
            <div>
              <span>待确认 prod 单</span>
              <span>{pendingConfirm ? pendingConfirm.id : '无'}</span>
            </div>
            <div>
              <span>未关闭任务</span>
              <span className="mono">{openTasks.length}</span>
            </div>
          </div>
          <p className="deliver-muted">
            对话在「工作台」里继续：选择工作区后即可发送。这里的问题会预填到输入框，不会自动发送。
          </p>
          <Link className="d-btn is-primary" to="/?tab=chat">
            打开对话
          </Link>
        </section>

        <section className="delivery-panel">
          <h2>可以问什么</h2>
          <ul className="delivery-ask-list">
            {asks.map((item) => (
              <li key={item.title}>
                <div>
                  <strong>{item.title}</strong>
                  <p>{item.question}</p>
                </div>
                <Link
                  className="d-btn is-sm"
                  to={`/?tab=chat&ask=${encodeURIComponent(item.question)}`}
                >
                  带入对话
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <h3 className="deliver-section-title">M1 能力与边界</h3>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="助手能力与边界">
        <table className="data-table">
          <thead>
            <tr>
              <th>能力</th>
              <th>能做什么</th>
              <th>确认规则</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">查部署</th>
              <td>部署单历史、当前版本、最近失败原因与时间</td>
              <td>只读</td>
            </tr>
            <tr>
              <th scope="row">查容器与日志</th>
              <td>容器状态、重启次数、最近日志、关键字定位</td>
              <td>只读</td>
            </tr>
            <tr>
              <th scope="row">解释失败</th>
              <td>把构建日志、探活结果、退出码翻译成大概率原因；证据不足就直说</td>
              <td>只读</td>
            </tr>
            <tr>
              <th scope="row">执行动作</th>
              <td>触发 test 部署、重启容器、回滚；批量动作一律拒绝</td>
              <td>test 直接执行；prod 必须点确认</td>
            </tr>
            <tr>
              <th scope="row">拒绝类</th>
              <td>改环境变量、删除容器、进容器 shell</td>
              <td>拒绝并给出平台路径</td>
            </tr>
          </tbody>
        </table>
      </div>
    </DeliveryShell>
  );
}
