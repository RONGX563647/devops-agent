/** 能力详情：状态、工具、绑定与最近审计；所有动作都重新拉详情，避免本地状态漂移。 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  deleteCapability,
  disableCapability,
  enableCapability,
  fetchCapability,
  probeCapability,
} from '../../api/capabilities';
import { ApiError } from '../../api/http';
import type { CapabilityItem, CapabilityPlacement } from '../../types/capability';
import { formatDateTime } from '../time';
import { PlacementBadge } from './PlacementBadge';
import { ProbeStatus } from './ProbeStatus';

const BINDING_LABELS: Record<string, string> = {
  global: '全局',
  workspace: '工作区',
  session: '会话',
};

const PLACEMENT_LABELS: Record<CapabilityPlacement, string> = {
  local: '本机',
  opensandbox: '沙箱',
  auto: '自动',
  remote: '远程',
};

interface Props {
  id: string;
  onEdit: (item: CapabilityItem) => void;
  onDeleted: () => void;
  onChanged: () => void | Promise<void>;
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败';
}

export function CapabilityDetail({ id, onEdit, onDeleted, onChanged }: Props) {
  const detail = useQuery({ queryKey: ['capability', id], queryFn: () => fetchCapability(id) });
  const [busy, setBusy] = useState<'probe' | 'toggle' | 'delete' | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const item = detail.data;

  async function act(kind: 'probe' | 'toggle', run: () => Promise<unknown>, done: string) {
    setBusy(kind);
    setError('');
    setNotice('');
    try {
      await run();
      await detail.refetch();
      await onChanged();
      setNotice(done);
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    if (!item) return;
    const okay =
      typeof window.confirm === 'function' &&
      window.confirm(`删除 ${item.name}？软删除后审计仍保留，但必须先解绑。`);
    if (!okay) return;
    setBusy('delete');
    setError('');
    try {
      await deleteCapability(item.id);
      await onChanged();
      onDeleted();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const body = (err.detail ?? null) as { code?: string } | null;
        setError(
          body?.code === 'capability_binding_conflict'
            ? '仍有绑定：先移除全局 / 会话绑定再删除。'
            : err.message,
        );
      } else {
        setError(describe(err));
      }
    } finally {
      setBusy(null);
    }
  }

  if (detail.isLoading) return <p className="muted">正在读取详情…</p>;
  if (detail.isError || !item) return <p className="error-text">能力详情读取失败。</p>;

  return (
    <section className="cap-detail" aria-label="能力详情">
      <header className="cap-detail-head">
        <div>
          <h2>{item.name}</h2>
          <p className="cap-detail-desc">{item.description || '暂无描述'}</p>
        </div>
        <span className="cap-badge">
          {item.builtin ? '内置 · ' : ''}
          {item.kind === 'mcp' ? 'MCP' : '技能'}
        </span>
      </header>

      <div className="cap-detail-status">
        <ProbeStatus enabled={item.enabled} health={item.health} error={item.last_error} />
        <PlacementBadge placement={item.placement} />
      </div>

      <dl className="cap-kv">
        <dt>传输</dt>
        <dd className="mono">{item.transport ?? '—'}</dd>
        <dt>位置</dt>
        <dd>{PLACEMENT_LABELS[item.placement]}</dd>
        <dt>工具</dt>
        <dd>
          {item.tool_count} 个（{item.write_tool_count} 写 / {item.tool_count - item.write_tool_count} 读）
        </dd>
        <dt>最近探测</dt>
        <dd>{item.last_probe_at ? formatDateTime(item.last_probe_at) : '从未'}</dd>
        <dt>上次错误</dt>
        <dd className={item.last_error ? 'error-text' : undefined}>{item.last_error || '—'}</dd>
      </dl>

      <div className="cap-form-actions">
        <button
          type="button"
          className="ghost-btn"
          disabled={busy !== null}
          onClick={() =>
            void act('probe', () => probeCapability(item.id), '探测完成，工具清单已刷新。')
          }
        >
          {busy === 'probe' ? '测试中…' : '测试连接'}
        </button>
        {!item.builtin && (
          <button
            type="button"
            className="ghost-btn"
            disabled={busy !== null}
            onClick={() => onEdit(item)}
          >
            编辑
          </button>
        )}
        <button
          type="button"
          className="primary-btn"
          disabled={busy !== null}
          onClick={() =>
            void act(
              'toggle',
              () => (item.enabled ? disableCapability(item.id) : enableCapability(item.id)),
              item.enabled ? '已停用，下一轮生效。' : '已启用，下一轮生效。',
            )
          }
        >
          {busy === 'toggle' ? '处理中…' : item.enabled ? '停用' : '启用'}
        </button>
        {!item.builtin && (
          <button
            type="button"
            className="danger-btn"
            disabled={busy !== null}
            onClick={() => void remove()}
          >
            {busy === 'delete' ? '删除中…' : '删除'}
          </button>
        )}
      </div>

      {notice && (
        <p className="hint" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}

      <h3 className="cap-section-title">工具清单</h3>
      {item.tools.length === 0 ? (
        <p className="muted">尚未发现工具；先测试连接。</p>
      ) : (
        <table className="data-table cap-tool-table">
          <thead>
            <tr>
              <th>名称</th>
              <th>可见名</th>
              <th>读写</th>
              <th>描述</th>
            </tr>
          </thead>
          <tbody>
            {item.tools.map((tool) => (
              <tr key={tool.name}>
                <td className="mono">{tool.name}</td>
                <td className="mono">{tool.exposed || '—'}</td>
                <td>{tool.read_only ? '只读' : '写'}</td>
                <td>{tool.description || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3 className="cap-section-title">绑定</h3>
      {item.bindings.length === 0 ? (
        <p className="muted">没有覆盖行，沿用全局开关。</p>
      ) : (
        <ul className="cap-bindings">
          {item.bindings.map((binding) => (
            <li key={`${binding.scope}:${binding.scope_id}`}>
              <span className="cap-badge">{BINDING_LABELS[binding.scope] ?? binding.scope}</span>
              <span className="mono">{binding.scope_id || '（默认）'}</span>
              <span className={binding.enabled ? 'cap-on' : 'cap-off'}>
                {binding.enabled ? '开' : '关'}
              </span>
            </li>
          ))}
        </ul>
      )}

      <h3 className="cap-section-title">最近审计</h3>
      {item.audit.length === 0 ? (
        <p className="muted">暂无审计记录。</p>
      ) : (
        <ol className="cap-audit">
          {item.audit.map((entry) => (
            <li key={entry.id}>
              <span className="mono">{entry.action}</span>
              <span className="muted">{entry.actor}</span>
              <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
