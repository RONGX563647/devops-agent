/** 容器详情：状态 / 镜像 / 日志 / 资源 / 环境变量，以及重启与删除的确认路径。 */
import { useMemo, useState } from 'react';
import { formatDateTime } from '../../../workspace/time';
import { deleteContainer, restartContainer } from '../demoStore';
import type { Container, EnvVar } from '../types';
import { ContainerBadge } from './StatusBadge';
import { Modal } from './Modal';

interface Props {
  container: Container;
  variables: EnvVar[];
  onClose: () => void;
}

const LOG_LINES = [
  '2026-12-03T09:12:01Z INFO  server starting on :8000',
  '2026-12-03T09:12:01Z INFO  loaded config from /app/config/config.yaml',
  '2026-12-03T09:12:02Z INFO  connected to redis 6379',
  '2026-12-03T09:12:02Z INFO  health endpoint ready at /health',
  '2026-12-03T09:14:10Z INFO  GET /health 200 38ms',
  '2026-12-03T09:16:22Z WARN  slow upstream /api/orders 812ms',
  '2026-12-03T09:18:03Z INFO  GET /api/orders 200 96ms',
  '2026-12-03T09:20:41Z INFO  scheduler tick: probes ok',
  '2026-12-03T09:22:12Z INFO  GET /health 200 41ms',
];

export function ContainerDetailModal({ container, variables, onClose }: Props) {
  const [query, setQuery] = useState('');
  const [confirming, setConfirming] = useState<'restart' | 'delete' | null>(null);
  const lines = useMemo(() => {
    const text = query.trim().toLowerCase();
    return text ? LOG_LINES.filter((line) => line.toLowerCase().includes(text)) : LOG_LINES;
  }, [query]);

  const prod = container.env === 'prod';

  function downloadLogs() {
    const blob = new Blob([LOG_LINES.join('\n')], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${container.service}-${container.env}.log`;
    link.click();
    URL.revokeObjectURL(url);
  }

  function restart() {
    if (prod && confirming !== 'restart') {
      setConfirming('restart');
      return;
    }
    restartContainer(container.id);
    setConfirming(null);
  }

  function remove() {
    if (confirming !== 'delete') {
      setConfirming('delete');
      return;
    }
    deleteContainer(container.id);
    onClose();
  }

  const footer = (
    <div className="deliver-form-actions">
      <button type="button" className="d-btn" onClick={onClose}>
        关闭
      </button>
      <button type="button" className="d-btn is-danger" onClick={remove}>
        删除容器
      </button>
      <button type="button" className="d-btn is-primary" onClick={restart}>
        重启容器
      </button>
    </div>
  );

  return (
    <Modal open title={`容器 · ${container.service}`} onClose={onClose} wide footer={footer}>
      <div className="delivery-detail-head">
        <div>
          <h3>
            {container.projectName} · {container.env} · {container.service}
          </h3>
          <p className="deliver-muted mono">
            {container.image} · {container.id}
          </p>
        </div>
        <ContainerBadge state={container.state} />
      </div>

      <div className="delivery-kv">
        <div>
          <span>启动时间</span>
          <span>{formatDateTime(container.startedAt)}</span>
        </div>
        <div>
          <span>重启次数</span>
          <span className="mono">{container.restarts}</span>
        </div>
        <div>
          <span>资源</span>
          <span className="mono">
            CPU {container.cpu} · 内存 {container.memory}
          </span>
        </div>
        <div>
          <span>健康检查</span>
          <span>
            {container.healthPath} · {container.healthNote}
          </span>
        </div>
      </div>

      <div className="deliver-log-toolbar">
        <label>
          <span className="deliver-muted">在日志中查找</span>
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
      <pre className="deliver-log" aria-label="容器日志">
        {lines.length > 0 ? lines.join('\n') : '没有匹配的日志行。'}
      </pre>

      <h4 className="deliver-section-title">环境变量（只读，值掩码）</h4>
      <ul className="deliver-recent">
        {variables.map((variable) => (
          <li key={variable.key}>
            <span className="mono">{variable.key}</span>
            <span className="mono">{variable.value}</span>
            <span className={`delivery-badge is-${variable.source === 'platform' ? 'warn' : 'muted'}`}>
              {variable.source === 'platform' ? '平台覆盖' : '仓库'}
            </span>
          </li>
        ))}
      </ul>

      {confirming && (
        <div className={confirming === 'delete' ? 'deliver-confirm is-danger' : 'deliver-confirm'} role="alert">
          {confirming === 'delete'
            ? '删除容器会停止服务，Agent 没有这个权限；只有显式操作才会执行。确认删除？'
            : '生产环境重启会短暂中断服务，确认现在重启？'}
          <div className="deliver-form-actions">
            <button type="button" className="d-btn" onClick={() => setConfirming(null)}>
              取消
            </button>
            <button
              type="button"
              className={confirming === 'delete' ? 'd-btn is-danger' : 'd-btn is-primary'}
              onClick={confirming === 'delete' ? remove : restart}
            >
              确认{confirming === 'delete' ? '删除' : '重启'}
            </button>
          </div>
        </div>
      )}

    </Modal>
  );
}
