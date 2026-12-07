/** 单条能力的卡片：开关、探测、会话覆盖与删除都在这里。
 *
 * 折叠不用 `<details>`：`<summary>` 里塞开关/按钮会让焦点与朗读都乱掉
 * （accordion 指南明确反对），所以改成「展开按钮 + aria-controls 区域」。
 * 开关是悲观更新：`enable` 先探测，成功才翻转；失败写回错误并提示。
 */

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import {
  clearCapabilityBinding,
  deleteCapability,
  fetchCapabilityDetail,
  probeCapability,
  setCapabilityBinding,
  setCapabilityEnabled,
} from '../../api/capabilities';
import type { CapabilityItem } from '../../types';
import { McpPanel, SkillPanel } from './CapabilityDetail';
import { reasonOf } from './errors';
import { useCapabilityWrite } from './hooks';

const PLACEMENT_LABEL: Record<string, string> = {
  local: '本机',
  opensandbox: '沙箱',
  auto: '自动',
  remote: '远端',
};

const HEALTH_LABEL: Record<string, string> = {
  ready: '就绪',
  failed: '探测失败',
  pending: '待探测',
};

export function placementOf(item: CapabilityItem): string {
  return PLACEMENT_LABEL[item.placement] ?? item.placement;
}

export function healthLabel(health: string): string {
  return HEALTH_LABEL[health] ?? health;
}

export function healthTone(health: string): string {
  return health === 'ready' ? 'is-ok' : 'is-warn';
}

interface CardProps {
  item: CapabilityItem;
  /** 本会话是否生效（三重闸门之后的结果）。 */
  effective: boolean;
  session: string | null;
  /** `pane` 用于右侧详情：常开、不渲染折叠按钮；默认是列表里的折叠卡。 */
  variant?: 'card' | 'pane';
}

function CardFacts({
  item,
  session,
  overrideLive,
  overrideLabel,
}: {
  item: CapabilityItem;
  session: string | null;
  overrideLive: boolean;
  overrideLabel: string;
}) {
  return (
    <dl className="cap-kv">
      {item.kind === 'mcp' ? (
        <>
          <dt>传输</dt>
          <dd className="mono">{item.transport ?? '—'}</dd>
          <dt>工具</dt>
          <dd>
            {item.tool_count} 个
            {item.write_tool_count > 0 ? ` · 其中 ${item.write_tool_count} 个会写` : ''}
          </dd>
        </>
      ) : (
        <>
          <dt>来源</dt>
          <dd>{item.builtin ? '随项目发布' : '用户导入'}</dd>
        </>
      )}
      <dt>最近探测</dt>
      <dd className="mono">{item.last_probe_at ?? '—'}</dd>
      {session && (
        <>
          <dt>本会话</dt>
          <dd>
            <span className={`cap-tag ${overrideLive ? 'is-ok' : 'is-warn'}`}>{overrideLabel}</span>
          </dd>
        </>
      )}
    </dl>
  );
}

function CardActions({
  item,
  session,
  hasOverride,
  busy,
  probePending,
  removePending,
  confirming,
  onProbe,
  onBind,
  onUnbind,
  onRemove,
  onAskDelete,
  onCancelDelete,
}: {
  item: CapabilityItem;
  session: string | null;
  hasOverride: boolean;
  busy: boolean;
  probePending: boolean;
  removePending: boolean;
  confirming: boolean;
  onProbe: () => void;
  onBind: (enabled: boolean) => void;
  onUnbind: () => void;
  onRemove: () => void;
  onAskDelete: () => void;
  onCancelDelete: () => void;
}) {
  return (
    <div className="cap-actions">
      <button type="button" onClick={onProbe} disabled={probePending}>
        {probePending ? '探测中…' : '重新探测'}
      </button>
      {session &&
        (hasOverride ? (
          <button type="button" onClick={onUnbind} disabled={busy}>
            恢复跟随全局
          </button>
        ) : (
          <button type="button" onClick={() => onBind(!item.enabled)} disabled={busy}>
            {item.enabled ? '仅本会话关闭' : '仅本会话打开'}
          </button>
        ))}
      {!item.builtin &&
        (confirming ? (
          <span className="cap-confirm">
            <button type="button" className="is-danger" onClick={onRemove} disabled={removePending}>
              {removePending ? '删除中…' : '确认删除'}
            </button>
            <button type="button" onClick={onCancelDelete}>
              取消
            </button>
          </span>
        ) : (
          <button type="button" onClick={onAskDelete}>
            删除
          </button>
        ))}
    </div>
  );
}

export function CapabilityCard({ item, effective, session, variant = 'card' }: CardProps) {
  const [open, setOpen] = useState(variant === 'pane');
  const [confirming, setConfirming] = useState(false);
  const panelId = `cap-panel-${item.id}`;
  const override = session
    ? item.bindings.find((entry) => entry.scope === 'session' && entry.scope_id === session)
    : undefined;
  // 详情要读磁盘（SKILL.md 正文、文件大小），只在展开时才拉。
  const detail = useQuery({
    queryKey: ['capability-detail', item.id],
    queryFn: () => fetchCapabilityDetail(item.id),
    enabled: open,
    retry: 0,
  });

  const toggle = useCapabilityWrite(
    () => setCapabilityEnabled(item.id, !item.enabled),
    (next) => `${next.enabled ? '已启用' : '已停用'} ${next.name}`,
  );
  const probe = useCapabilityWrite(
    () => probeCapability(item.id),
    (result) => `${item.name} 探测完成：${result.tools.length} 个工具`,
  );
  const bind = useCapabilityWrite(
    (enabled: boolean) => setCapabilityBinding(item.id, 'session', session ?? '', enabled),
    (next) => (next.enabled ? `${next.name} 已仅在本会话打开` : `${next.name} 已仅在本会话关闭`),
  );
  const unbind = useCapabilityWrite(
    () => clearCapabilityBinding(item.id, 'session', session ?? ''),
    (next) => `${next.name} 已恢复跟随全局`,
  );
  // 删除前先停用：后端只在「还在用」时 409，用户不必自己记得这个顺序。
  const remove = useCapabilityWrite(
    async () => {
      if (item.enabled) await setCapabilityEnabled(item.id, false);
      await deleteCapability(item.id);
    },
    () => `已删除 ${item.name}`,
    () => setConfirming(false),
  );

  const overrideLabel = override ? (override.enabled ? '单独打开' : '单独关闭') : '跟随全局';
  const overrideLive = override ? override.enabled : item.enabled;
  const busy = toggle.isPending || bind.isPending || unbind.isPending;

  return (
    <article className={`cap-card${variant === 'pane' ? ' cap-card-pane' : ''}`}>
      <div className="cap-card-head">
        {variant === 'pane' ? (
          <span className="cap-card-name">{item.name}</span>
        ) : (
          <button
            type="button"
            className="cap-disclosure"
            aria-expanded={open}
            aria-controls={panelId}
            onClick={() => setOpen((value) => !value)}
          >
            <span className={`cap-chevron${open ? ' is-open' : ''}`} aria-hidden="true" />
            <span className="cap-card-name">{item.name}</span>
          </button>
        )}
        <span className="cap-tags">
          <span className={`cap-tag ${healthTone(item.health)}`}>{healthLabel(item.health)}</span>
          <span className="cap-tag">{placementOf(item)}</span>
          {item.builtin && <span className="cap-tag">内置</span>}
          {!effective && <span className="cap-tag is-warn">本会话未生效</span>}
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={item.enabled}
          aria-label={`${item.name}：${item.enabled ? '已启用' : '未启用'}`}
          className={`cap-switch${item.enabled ? ' is-on' : ''}`}
          disabled={busy}
          onClick={() => toggle.mutate()}
        >
          <span className="cap-switch-track" aria-hidden="true">
            <span className="cap-switch-thumb" />
          </span>
          <span className="cap-switch-text">{item.enabled ? '已启用' : '未启用'}</span>
        </button>
      </div>

      {open && (
        <div className="cap-card-body" id={panelId}>
          <p>{item.description || '（没有写说明）'}</p>
          <CardFacts
            item={item}
            session={session}
            overrideLive={overrideLive}
            overrideLabel={overrideLabel}
          />

          {detail.isLoading && <p className="cap-hint">正在读取详情…</p>}
          {detail.isError && (
            <p className="cap-hint">
              详情读取失败：{reasonOf(detail.error)}（下面的操作仍然可用）
            </p>
          )}
          {detail.data?.kind === 'skill' && <SkillPanel detail={detail.data.detail} />}
          {detail.data?.kind === 'mcp' && (
            <McpPanel detail={detail.data.detail} tools={detail.data.tools} />
          )}

          {item.last_error && <p className="error-text">{item.last_error}</p>}

          <CardActions
            item={item}
            session={session}
            hasOverride={Boolean(override)}
            busy={busy}
            probePending={probe.isPending}
            removePending={remove.isPending}
            confirming={confirming}
            onProbe={() => probe.mutate()}
            onBind={(enabled) => bind.mutate(enabled)}
            onUnbind={() => unbind.mutate()}
            onRemove={() => remove.mutate()}
            onAskDelete={() => setConfirming(true)}
            onCancelDelete={() => setConfirming(false)}
          />
          {!item.enabled && (
            <p className="cap-hint">
              停用只影响下一轮装配；已在本轮下发的工具不会中途撤销。
            </p>
          )}
        </div>
      )}
    </article>
  );
}
