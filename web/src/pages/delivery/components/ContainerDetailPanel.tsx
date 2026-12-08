import { useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { formatDateTime } from '../../../workspace/time';
import type { Container, EnvVar } from '../types';
import { ContainerBadge } from './StatusBadge';

const TABS = [
  { key: 'overview', label: '概览' },
  { key: 'logs', label: '日志' },
  { key: 'env', label: '环境变量' },
] as const;

type TabKey = (typeof TABS)[number]['key'];

export function ContainerDetailPanel({
  container,
  variables,
  onProbe,
  probing,
}: {
  container: Container;
  variables: EnvVar[];
  onProbe: (container: Container) => void;
  probing: boolean;
}) {
  const [tab, setTab] = useState<TabKey>('overview');
  const [query, setQuery] = useState('');
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const panelId = useId();
  const logLines = useMemo(() => container.logs.split('\n'), [container.logs]);
  const lines = useMemo(() => {
    const text = query.trim().toLowerCase();
    return text ? logLines.filter((line) => line.toLowerCase().includes(text)) : logLines;
  }, [logLines, query]);

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number | null = null;
    if (event.key === 'ArrowRight') next = (index + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    if (next === null) return;
    event.preventDefault();
    setTab(TABS[next].key);
    tabRefs.current[next]?.focus();
  }

  function downloadLogs() {
    const blob = new Blob([logLines.join('\n')], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${container.service}-${container.env}.log`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="cockpit-detail" aria-label={`容器 ${container.service}`}>
      <header className="cockpit-detail-head">
        <div className="cockpit-detail-title">
          <strong className="cockpit-detail-version">{container.service}</strong>
          <ContainerBadge state={container.state} />
          <span className="cockpit-detail-meta mono">
            {container.projectName} · {container.env} · {container.image}
          </span>
        </div>
        <div className="cockpit-detail-actions">
          <button
            type="button"
            className="d-btn is-sm is-primary"
            disabled={probing}
            onClick={() => onProbe(container)}
          >
            {probing ? '探活中…' : '立即探活'}
          </button>
        </div>
      </header>

      {container.state === 'unhealthy' && (
        <div className="cockpit-callout is-danger" role="note">
          <div>
            <strong>容器不健康</strong>
            <span>
              {container.healthPath} · {container.healthNote}
              ，建议先看日志，再决定是否回滚部署单。
            </span>
          </div>
          <button
            type="button"
            className="d-btn is-sm is-primary"
            disabled={probing}
            onClick={() => onProbe(container)}
          >
            {probing ? '探活中…' : '重新探活'}
          </button>
        </div>
      )}

      <div className="cockpit-tabs" role="tablist" aria-label="容器视图">
        {TABS.map((item, index) => {
          const active = tab === item.key;
          return (
            <button
              key={item.key}
              ref={(node) => {
                tabRefs.current[index] = node;
              }}
              type="button"
              role="tab"
              id={`${panelId}-${item.key}`}
              aria-selected={active}
              aria-controls={`${panelId}-panel`}
              tabIndex={active ? 0 : -1}
              className={`cockpit-tab${active ? ' is-active' : ''}`}
              onClick={() => setTab(item.key)}
              onKeyDown={(event) => onTabKey(event, index)}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      <div
        className="cockpit-tabpanel"
        role="tabpanel"
        id={`${panelId}-panel`}
        aria-labelledby={`${panelId}-${tab}`}
      >
        {tab === 'overview' && (
          <>
            <dl className="cockpit-facts">
            <div>
              <dt>镜像</dt>
              <dd className="mono">{container.image}</dd>
            </div>
            <div>
              <dt>SHA</dt>
              <dd className="mono">{container.sha}</dd>
            </div>
            <div>
              <dt>启动时间</dt>
              <dd>{formatDateTime(container.startedAt)}</dd>
            </div>
            <div>
              <dt>重启次数</dt>
              <dd className="mono">{container.restarts}</dd>
            </div>
            <div>
              <dt>资源</dt>
              <dd className="mono">
                CPU {container.cpu} · 内存 {container.memory}
              </dd>
            </div>
            <div>
              <dt>端口</dt>
              <dd className="mono">{container.ports.join(', ') || '—'}</dd>
            </div>
            <div>
              <dt>健康检查</dt>
              <dd>
                {container.healthPath} · {container.healthNote}
              </dd>
            </div>
            <div>
              <dt>容器 ID</dt>
              <dd className="mono">{container.id}</dd>
            </div>
            </dl>
            <h4 className="deliver-section-title">最近日志</h4>
            <pre className="deliver-log is-compact" aria-label="最近容器日志">
              {logLines.slice(-5).join('\n') || '暂无日志。'}
            </pre>
          </>
        )}

        {tab === 'logs' && (
          <>
            <div className="deliver-log-toolbar">
              <label>
                <span className="deliver-muted">查找</span>
                <input
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="关键字，例如 502 / redis"
                  aria-label="搜索容器日志"
                />
              </label>
              <span className="deliver-muted">最近 2000 行 · 保留 7 天 / 500MB</span>
              <button type="button" className="d-btn is-sm" onClick={downloadLogs}>
                下载日志
              </button>
            </div>
            <pre className="deliver-log is-tall" aria-label="容器日志">
              {lines.length > 0 ? lines.join('\n') : '没有匹配的日志行。'}
            </pre>
          </>
        )}

        {tab === 'env' && (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="容器环境变量">
            <table className="data-table">
              <thead>
                <tr>
                  <th>键</th>
                  <th>生效值</th>
                  <th>来源</th>
                </tr>
              </thead>
              <tbody>
                {variables.map((variable) => (
                  <tr key={variable.key}>
                    <th scope="row" className="mono">
                      {variable.key}
                    </th>
                    <td className="mono">{variable.value}</td>
                    <td>
                      <span
                        className={`delivery-badge is-${variable.source === 'platform' ? 'warn' : 'muted'}`}
                      >
                        {variable.source === 'platform' ? '平台覆盖' : '仓库'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="cockpit-note">值在界面掩码；改值走项目设置并重新部署生效。</p>
          </div>
        )}
      </div>
    </section>
  );
}
