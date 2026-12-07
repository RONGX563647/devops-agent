import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { patchSessionModelConfig, fetchModels } from '../../api/client';
import { ApiError } from '../../api/http';
import type { AggregatedModel, ModelConfig, ModelsAggregate } from '../../types';
import { formatTokens } from '../ContextRing';

interface Props {
  session: string;
  config: ModelConfig | undefined;
  onChanged: () => void;
}

const POPOVER_ATTR = { popover: 'manual' } as unknown as Record<string, string>;

const POPOVER_SUPPORTED =
  typeof HTMLElement !== 'undefined' &&
  typeof (HTMLElement.prototype as { showPopover?: unknown }).showPopover === 'function';

interface RejectInfo {
  message: string;
  available: string[];
}

function windowLabel(model: AggregatedModel): string {
  return model.context ? formatTokens(model.context) : '窗口未知';
}

function usePopover(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const supported = typeof el.showPopover === 'function';
    if (open) {
      const rect = el.parentElement?.getBoundingClientRect();
      if (rect) {
        const left = Math.min(Math.max(8, rect.left), window.innerWidth - 368);
        setPos({ left, top: Math.max(8, window.innerHeight - rect.top + 8) });
      }
      if (supported) el.showPopover();
      else el.setAttribute('data-open', '');
    } else {
      if (supported && el.matches(':popover-open')) el.hidePopover();
      el.removeAttribute('data-open');
    }
    return undefined;
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  return { ref, pos };
}

export function ModelPicker({ session, config, onChanged }: Props) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<ModelsAggregate | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [manual, setManual] = useState(false);
  const [manualName, setManualName] = useState('');
  const [reject, setReject] = useState<RejectInfo | null>(null);
  const chipRef = useRef<HTMLButtonElement | null>(null);
  const { ref, pos } = usePopover(open, () => setOpen(false));

  const current = config?.effective;
  const providerId = current?.provider || config?.catalog?.provider || '';
  const providerLabel =
    data?.providers.find((item) => item.id === providerId)?.label || providerId || '默认网关';

  async function load(force: boolean) {
    setLoading(true);
    setError('');
    try {
      setData(await fetchModels({ refresh: force }));
    } catch {
      setError('读不到模型列表：所有网关都没有响应。检查 key 与地址后再试。');
      setData(null);
    } finally {
      setLoading(false);
    }
  }

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !data) void load(false);
  }

  async function commit(provider: string, model: string) {
    setReject(null);
    try {
      await patchSessionModelConfig(session, { provider, model });
      onChanged();
      setOpen(false);
      chipRef.current?.focus();
    } catch (err) {
      const detail = err instanceof ApiError ? (err.detail as Record<string, unknown> | null) : null;
      if (detail && detail.code === 'model_not_in_provider') {
        setReject({
          message: `「${String(detail.model)}」不在这个网关上，换一个：`,
          available: (detail.available as string[] | undefined) ?? [],
        });
        return;
      }
      setReject({ message: '切换失败：服务端拒绝了这次修改', available: [] });
    }
  }

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const items = (data?.items ?? []).filter(
      (item) => !needle || item.model.toLowerCase().includes(needle),
    );
    const map = new Map<string, AggregatedModel[]>();
    for (const item of items) {
      const key = item.provider_label || item.provider;
      map.set(key, [...(map.get(key) ?? []), item]);
    }
    return [...map.entries()];
  }, [data, query]);

  const failed = (data?.providers ?? []).filter((item) => item.code !== 'ok');

  return (
    <div className="mp-wrap">
      <button
        ref={chipRef}
        type="button"
        className={`mp-chip${open ? ' is-open' : ''}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="选择模型"
        title="切换本次会话使用的模型"
        onClick={toggle}
      >
        <span className="mp-chip-label">模型</span>
        <span className="mp-chip-name">{current?.model || '未选择'}</span>
        {current?.context_size ? (
          <span className="mp-chip-meta">{formatTokens(current.context_size)}</span>
        ) : null}
        <span className="mp-chip-caret" aria-hidden="true">
          ▾
        </span>
      </button>

      {open && (
        <div
          ref={ref}
          className="mp-panel"
          role="dialog"
          aria-label="选择模型"
          {...(POPOVER_SUPPORTED ? POPOVER_ATTR : {})}
          style={pos ? { left: pos.left, bottom: pos.top } : undefined}
        >
          <div className="mp-head">
            <input
              autoFocus
              className="mp-search"
              aria-label="搜索模型"
              placeholder="搜索模型…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button
              type="button"
              className="ghost-btn"
              disabled={loading}
              onClick={() => void load(true)}
            >
              {loading ? '刷新中…' : '刷新'}
            </button>
          </div>

          {error && <p className="mp-error">{error}</p>}
          {failed.length > 0 && (
            <p className="mp-warn">
              {failed.length} 个网关的模型没取到：
              {failed.map((item) => `${item.label} ${item.code}`).join('、')}
            </p>
          )}
          {reject && (
            <div className="mp-error" role="alert">
              <p>{reject.message}</p>
              {reject.available.length > 0 && (
                <p className="mp-available">
                  {reject.available.map((name) => (
                    <button
                      key={name}
                      type="button"
                      className="mp-available-item"
                      onClick={() => void commit(providerId, name)}
                    >
                      {name}
                    </button>
                  ))}
                </p>
              )}
            </div>
          )}

          <div className="mp-list" role="listbox" aria-label="可用模型">
            {loading && !data && <p className="mp-empty">正在向各网关取模型…</p>}
            {!loading && groups.length === 0 && !error && (
              <p className="mp-empty">没有匹配的模型。可以手动输入名字。</p>
            )}
            {groups.map(([label, items]) => (
              <section key={label} className="mp-group">
                <h3 className="mp-group-head">
                  <span>{label}</span>
                  <span className="mp-group-meta">{items.length} 个可用</span>
                </h3>
                {items.map((item) => {
                  const selected = item.provider === providerId && item.model === current?.model;
                  return (
                    <button
                      key={`${item.provider}:${item.model}`}
                      type="button"
                      role="option"
                      aria-selected={selected}
                      className={`mp-item${selected ? ' is-selected' : ''}`}
                      onClick={() => void commit(item.provider, item.model)}
                    >
                      <span className="mp-item-name">{item.model}</span>
                      <span className="mp-item-meta">{windowLabel(item)}</span>
                      {item.status === 'deprecated' && (
                        <span className="mp-item-badge">已弃用</span>
                      )}
                    </button>
                  );
                })}
              </section>
            ))}
          </div>

          <div className="mp-pick-foot">
            {manual ? (
              <div className="mp-manual">
                <input
                  className="mp-search mono"
                  aria-label="手动输入模型名"
                  placeholder="模型名，例如 qwen3-max"
                  value={manualName}
                  onChange={(event) => setManualName(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && manualName.trim()) {
                      void commit(providerId, manualName.trim());
                    }
                  }}
                />
                <button
                  type="button"
                  className="ghost-btn"
                  disabled={!manualName.trim()}
                  onClick={() => void commit(providerId, manualName.trim())}
                >
                  使用
                </button>
              </div>
            ) : (
              <button type="button" className="mp-link" onClick={() => setManual(true)}>
                手动输入模型名…
              </button>
            )}
            <Link
              className="mp-link"
              to="/?tab=settings&section=model"
              onClick={() => setOpen(false)}
            >
              模型参数 ›
            </Link>
          </div>
        </div>
      )}
      <span className="mp-note" title={`当前网关：${providerLabel}`}>
        {providerLabel}
      </span>
    </div>
  );
}
