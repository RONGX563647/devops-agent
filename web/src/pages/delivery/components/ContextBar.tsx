/** 项目 / 环境上下文条：所有交付页共用同一个 URL 选择。 */
import type { DeliveryContextValue } from '../useDeliveryContext';

export function ContextBar({ ctx, showEnv = true }: { ctx: DeliveryContextValue; showEnv?: boolean }) {
  const { data, project, projectId, env, setContext } = ctx;
  const environment = project?.environments.find((item) => item.name === env);

  return (
    <div className="delivery-context">
      <label className="delivery-context-field">
        <span>项目</span>
        <select
          aria-label="选择项目"
          value={projectId}
          onChange={(event) => setContext({ projectId: event.target.value })}
        >
          {data.projects.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </label>
      {showEnv && (
        <div className="delivery-env" role="group" aria-label="选择环境">
          {(['test', 'prod'] as const).map((name) => (
            <button
              key={name}
              type="button"
              className={`delivery-env-btn${env === name ? ' is-active' : ''}`}
              aria-pressed={env === name}
              onClick={() => setContext({ env: name })}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <span className="delivery-context-meta">
        {showEnv
          ? `${environment ? environment.domain : '环境未配置'}${env === 'prod' ? ' · 变更需确认' : ''}`
          : (project?.repo ?? '项目未配置')}
      </span>
      <span className="delivery-demo-badge">示例数据</span>
    </div>
  );
}
