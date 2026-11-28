/** MCP 列表：搜索 + 新增 + 行内启停。
 *
 * 启停是悲观链路：点击即进入 pending，先乐观翻转给即时反馈，
 * 失败立刻回滚并给出原因——「看起来开了、实际没开」是最危险的假象。
 */
import { useId, useState } from 'react';
import { disableCapability, enableCapability } from '../../api/capabilities';
import type { CapabilityItem } from '../../types/capability';
import { PlacementBadge } from './PlacementBadge';
import { ProbeStatus } from './ProbeStatus';

interface Props {
  items: CapabilityItem[];
  selectedId: string | null;
  loading?: boolean;
  error?: boolean;
  onSelect: (id: string) => void;
  onCreate: () => void;
  /** 写入成功后刷新列表；返回 Promise 时等重取完成再丢弃本地覆盖值。 */
  onChanged: () => void | Promise<void>;
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败';
}

export function McpList({
  items,
  selectedId,
  loading = false,
  error = false,
  onSelect,
  onCreate,
  onChanged,
}: Props) {
  const searchId = useId();
  const [query, setQuery] = useState('');
  const [pending, setPending] = useState<Record<string, boolean>>({});
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [failures, setFailures] = useState<Record<string, string>>({});
  const needle = query.trim().toLowerCase();
  const shown = needle
    ? items.filter(
        (item) =>
          item.name.toLowerCase().includes(needle) ||
          item.description.toLowerCase().includes(needle),
      )
    : items;

  const isOn = (item: CapabilityItem) => overrides[item.id] ?? item.enabled;

  /** 切换全局启停：乐观翻转 → 调接口 → 失败回滚。 */
  async function toggle(item: CapabilityItem) {
    const next = !isOn(item);
    setOverrides((prev) => ({ ...prev, [item.id]: next }));
    setPending((prev) => ({ ...prev, [item.id]: true }));
    setFailures((prev) => ({ ...prev, [item.id]: '' }));
    try {
      if (next) await enableCapability(item.id);
      else await disableCapability(item.id);
      await onChanged();
      setOverrides((prev) => {
        const rest = { ...prev };
        delete rest[item.id];
        return rest;
      });
    } catch (err) {
      setOverrides((prev) => ({ ...prev, [item.id]: !next }));
      setFailures((prev) => ({ ...prev, [item.id]: describe(err) }));
    } finally {
      setPending((prev) => {
        const rest = { ...prev };
        delete rest[item.id];
        return rest;
      });
    }
  }

  return (
    <section className="cap-section" aria-label="MCP 服务">
      <div className="cap-toolbar">
        <div role="search" className="cap-search">
          <label htmlFor={searchId}>搜索</label>
          <input
            id={searchId}
            type="search"
            value={query}
            placeholder="名称或描述"
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        <button type="button" className="primary-btn cap-create" onClick={onCreate}>
          + 新增 MCP
        </button>
      </div>

      {loading && <p className="muted">正在读取 MCP 列表…</p>}
      {error && <p className="error-text">MCP 列表读取失败。</p>}
      {!loading && !error && items.length === 0 && (
        <p className="muted">还没有 MCP 服务。点「新增 MCP」注册一个。</p>
      )}
      {!loading && !error && items.length > 0 && shown.length === 0 && (
        <p className="muted">没有匹配「{query}」的 MCP。</p>
      )}

      <ul className="cap-list">
        {shown.map((item) => {
          const on = isOn(item);
          const busy = Boolean(pending[item.id]);
          const selected = item.id === selectedId;
          return (
            <li key={item.id} className={`cap-row${selected ? ' is-selected' : ''}`}>
              <button
                type="button"
                className="cap-row-main"
                aria-current={selected ? 'true' : undefined}
                onClick={() => onSelect(item.id)}
              >
                <span className="cap-row-name">{item.name}</span>
                <span className="cap-row-meta">
                  <span className="mono">{item.transport ?? '—'}</span>
                  <span aria-hidden="true">·</span>
                  <PlacementBadge placement={item.placement} />
                  <ProbeStatus enabled={item.enabled} health={item.health} />
                  <span className="cap-row-tools">
                    {item.enabled ? `${item.tool_count} 个工具` : '—'}
                  </span>
                </span>
              </button>
              <button
                type="button"
                role="switch"
                aria-checked={on}
                aria-label={`启用 ${item.name}`}
                className="cap-switch"
                disabled={busy}
                onClick={() => void toggle(item)}
              >
                <span className="cap-switch-thumb" aria-hidden="true" />
              </button>
              {failures[item.id] ? (
                <span className="cap-row-error" role="alert">
                  {failures[item.id]}
                </span>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
