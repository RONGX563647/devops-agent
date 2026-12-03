/** 项目：一个仓库 / compose 文件，生成 test 与 prod 两套环境。
 *
 * 仓库决定服务清单、Dockerfile、镜像与端口；平台只覆盖环境变量、域名与健康检查路径。
 */
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { formatAgo } from '../../workspace/time';
import { DeployBadge } from './components/StatusBadge';
import { ProjectCreateModal } from './components/ProjectCreateModal';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';

export function Projects() {
  const ctx = useDeliveryContext();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const project = ctx.project;
  const environment = project?.environments.find((item) => item.name === ctx.env);
  const deployments = ctx.data.deployments
    .filter((item) => item.projectId === project?.id && item.env === ctx.env)
    .slice(0, 3);

  return (
    <DeliveryShell
      title="项目"
      subtitle="一个 Git 仓库 + 一份 compose 清单；test 自动部署，prod 只认 tag 与人工确认"
      actions={
        <button type="button" className="d-btn is-primary" onClick={() => setCreating(true)}>
          接入项目
        </button>
      }
    >
      <div className="delivery-split">
        <aside className="delivery-rail" aria-label="项目列表">
          {ctx.data.projects.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`delivery-rail-item${item.id === project?.id ? ' is-active' : ''}`}
              onClick={() => ctx.setContext({ projectId: item.id })}
            >
              <span className="delivery-rail-name">{item.name}</span>
              <span className="delivery-rail-meta mono">{item.repo}</span>
              <span className="delivery-rail-foot">
                <span className="delivery-chip">test</span>
                <span className="delivery-chip">prod</span>
                <span className="mono">{item.services.length} 个服务</span>
              </span>
            </button>
          ))}
          {ctx.data.projects.length === 0 && (
            <p className="deliver-empty">还没有项目：先在右上角接入一个 Git 仓库。</p>
          )}
        </aside>

        <section className="delivery-detail" aria-label="项目详情">
          {project ? (
            <>
              <div className="delivery-detail-head">
                <div>
                  <h2>{project.name}</h2>
                  <p className="deliver-muted">
                    {project.repo} · 分支 {project.branch} · 负责人 {project.owner}
                  </p>
                </div>
                <div className="delivery-head-actions">
                  <button
                    type="button"
                    className="d-btn is-primary"
                    onClick={() =>
                      navigate(`/deployments?project=${project.id}&env=${ctx.env}`)
                    }
                  >
                    发起部署
                  </button>
                  <button
                    type="button"
                    className="d-btn"
                    onClick={() => navigate(`/containers?project=${project.id}&env=${ctx.env}`)}
                  >
                    查看容器
                  </button>
                </div>
              </div>

              <div className="delivery-upstream">
                配置真源：服务清单 / Dockerfile / 镜像与端口以仓库为准；环境变量、域名、健康检查路径由平台覆盖。
                每个部署单在执行前固化「仓库解析 + 平台覆盖 + 变量哈希」快照，回滚连配置一起恢复。
              </div>

              <h3 className="deliver-section-title">服务清单（仓库只读）</h3>
              <div className="table-scroll" tabIndex={0} role="region" aria-label="服务清单">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>服务</th>
                      <th>镜像</th>
                      <th>端口</th>
                      <th>依赖</th>
                      <th>健康检查</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.services.map((service) => (
                      <tr key={service.name}>
                        <th scope="row">{service.name}</th>
                        <td className="mono">{service.image}</td>
                        <td className="mono">{service.ports.join(', ') || '—'}</td>
                        <td>{service.dependsOn.join(', ') || '—'}</td>
                        <td className="mono">{service.healthPath}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <h3 className="deliver-section-title">环境</h3>
              <div className="table-scroll" tabIndex={0} role="region" aria-label="环境清单">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>环境</th>
                      <th>域名</th>
                      <th>运行时</th>
                      <th>变量</th>
                      <th>策略</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.environments.map((item) => (
                      <tr key={item.name}>
                        <th scope="row">
                          <span className={`delivery-chip${item.name === 'prod' ? ' is-warn' : ''}`}>
                            {item.name}
                          </span>
                        </th>
                        <td className="mono">{item.domain}</td>
                        <td>{item.runtime}</td>
                        <td className="mono">{item.variables.length} 个</td>
                        <td>{item.name === 'prod' ? 'tag / 手动 + 人工确认' : 'push main 自动部署'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <h3 className="deliver-section-title">
                环境变量 · {ctx.env}（值掩码；改值后需重新部署）
              </h3>
              <div className="table-scroll" tabIndex={0} role="region" aria-label="环境变量">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>键</th>
                      <th>生效值</th>
                      <th>来源</th>
                      <th>仓库原值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(environment?.variables ?? []).map((variable) => (
                      <tr key={variable.key}>
                        <th scope="row" className="mono">
                          {variable.key}
                        </th>
                        <td className="mono">{variable.value}</td>
                        <td>
                          <span className={`delivery-badge is-${variable.source === 'platform' ? 'warn' : 'muted'}`}>
                            {variable.source === 'platform' ? '平台覆盖' : '仓库'}
                          </span>
                        </td>
                        <td className="mono deliver-muted">{variable.repoValue ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <h3 className="deliver-section-title">最近部署 · {ctx.env}</h3>
              {deployments.length > 0 ? (
                <ul className="deliver-recent">
                  {deployments.map((item) => (
                    <li key={item.id}>
                      <span className="mono">{item.id}</span>
                      <DeployBadge state={item.state} />
                      <span className="deliver-muted">{item.version}</span>
                      <span className="deliver-muted">{formatAgo(item.createdAt)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="deliver-muted">这个环境还没有部署记录。</p>
              )}
            </>
          ) : (
            <p className="deliver-empty">还没有可展示的项目。</p>
          )}
        </section>
      </div>

      <ProjectCreateModal
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(projectId) => ctx.setContext({ projectId })}
      />
    </DeliveryShell>
  );
}
