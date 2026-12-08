import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { fetchContext, fetchToolSchemas, type ToolSchema } from '../api/client';
import {
  fetchCapabilities,
  fetchEffectiveCapabilities,
  fetchToolPreflight,
} from '../api/capabilities';
import { usePaneResize } from '../components/usePaneResize';
import type { CapabilityItem, ToolPreflight, ToolReadiness } from '../types';
import { AddCapability } from './capabilities/AddCapability';
import {
  CapabilityCard,
  healthLabel,
  healthTone,
} from './capabilities/CapabilityCard';

const HIDDEN_REASON: Record<string, string> = {
  disabled: '本会话未打开',
  unhealthy: '探测未就绪',
  permission: '当前权限档不允许',
};

function readinessMap(preflight: ToolPreflight | undefined): Map<string, ToolReadiness> {
  const map = new Map<string, ToolReadiness>();
  for (const item of preflight?.tools ?? []) map.set(item.tool.toLowerCase(), item);
  return map;
}

type Selection =
  | { kind: 'tool'; name: string }
  | { kind: 'skill' | 'mcp'; id: string };

type CapabilityEntry =
  | { kind: 'tool'; key: string; schema: ToolSchema }
  | { kind: 'skill' | 'mcp'; key: string; item: CapabilityItem };

function selectionKey(selected: Selection | null): string {
  if (selected === null) return '';
  return selected.kind === 'tool' ? `tool:${selected.name}` : `${selected.kind}:${selected.id}`;
}

function entryTitle(active: CapabilityEntry | null): string {
  if (active === null) return '能力详情';
  return active.kind === 'tool' ? active.schema.function.name : active.item.name;
}

function toolEmptyText(loading: boolean, error: boolean): string {
  if (loading) return '正在读取…';
  if (error) return '工具清单读取失败。';
  return '这个档位下没有可用工具。';
}

function DetailPane({
  active,
  ready,
  mcpToolNames,
  session,
}: {
  active: CapabilityEntry | null;
  ready: Map<string, ToolReadiness>;
  mcpToolNames: Set<string>;
  session: string | null;
}) {
  if (active === null) return <p className="muted">没有可展示的能力。</p>;
  if (active.kind === 'tool') {
    return (
      <ToolDetail
        schema={active.schema}
        ready={ready.get(active.schema.function.name.toLowerCase())}
        fromMcp={mcpToolNames.has(active.schema.function.name)}
      />
    );
  }
  return (
    <CapabilityCard
      key={active.item.id}
      item={active.item}
      effective={active.item.effective}
      session={session}
      variant="pane"
    />
  );
}

function toolKey(schema: ToolSchema): string {
  return `tool:${schema.function.name}`;
}

function capabilityKey(item: CapabilityItem): string {
  return `${item.kind}:${item.id}`;
}

function NavItem({
  active,
  title,
  meta,
  onSelect,
}: {
  active: boolean;
  title: string;
  meta: ReactNode;
  onSelect: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        className={`cap-nav-item${active ? ' is-active' : ''}`}
        aria-current={active ? 'true' : undefined}
        onClick={onSelect}
      >
        <span className="cap-nav-name mono">{title}</span>
        <span className="cap-nav-meta">{meta}</span>
      </button>
    </li>
  );
}

function NavGroup({
  id,
  kind,
  title,
  count,
  empty,
  children,
}: {
  id: string;
  kind: 'tool' | 'skill' | 'mcp';
  title: string;
  count: number;
  empty: string;
  children: ReactNode;
}) {
  return (
    <section className="cap-group" data-kind={kind} aria-labelledby={id}>
      <h3 id={id}>
        {title}
        <span className="cap-count">{count}</span>
      </h3>
      {count === 0 ? <p className="muted cap-nav-empty">{empty}</p> : <ul>{children}</ul>}
    </section>
  );
}

function ToolDetail({
  schema,
  ready,
  fromMcp,
}: {
  schema: ToolSchema;
  ready: ToolReadiness | undefined;
  fromMcp: boolean;
}) {
  const missing = ready && !ready.available ? ready : null;
  return (
    <>
      <h2 className="cap-detail-title mono">{schema.function.name}</h2>
      <div className="cap-tags">
        <span className="cap-tag">{fromMcp ? 'MCP 工具' : '内置工具'}</span>
        {missing ? (
          <span className="cap-tag is-warn">缺 {missing.binary}</span>
        ) : (
          <span className="cap-tag is-ok">就绪</span>
        )}
      </div>
      <p className="cap-detail-desc">{schema.function.description || '（无说明）'}</p>
      <dl className="cap-kv">
        <dt>依赖</dt>
        <dd>
          {missing ? (
            <span className="cap-state is-warn">
              缺 {missing.binary}
              <span className="cap-hint">{missing.install_hint}</span>
            </span>
          ) : (
            <span className="cap-state is-ok">依赖齐全</span>
          )}
        </dd>
        <dt>来源</dt>
        <dd>{fromMcp ? 'MCP 服务器提供' : '框架内置'}</dd>
      </dl>
    </>
  );
}

export function CapabilityTab({ session }: { session: string | null }) {
  const context = useQuery({
    queryKey: ['context', session],
    queryFn: () => fetchContext(session ?? undefined),
    retry: 0,
    staleTime: 30_000,
  });
  const profile = context.data?.profile ?? '';
  const schemas = useQuery({
    queryKey: ['tool-schemas', session, profile],
    queryFn: () => fetchToolSchemas(profile || undefined, session ?? undefined),
    retry: 0,
  });
  const preflight = useQuery({
    queryKey: ['tools-preflight'],
    queryFn: fetchToolPreflight,
    retry: 0,
    staleTime: 60_000,
  });
  const capabilities = useQuery({
    queryKey: ['capabilities', session],
    queryFn: () => fetchCapabilities({ sessionId: session ?? '' }),
    retry: 0,
  });
  const effective = useQuery({
    queryKey: ['capabilities-effective', session, profile],
    queryFn: () =>
      fetchEffectiveCapabilities({ sessionId: session ?? '', profile: profile || 'workspace' }),
    retry: 0,
  });
  const [selected, setSelected] = useState<Selection | null>(null);
  const {
    resizing: paneResizing,
    containerRef: paneRef,
    handleProps: paneHandleProps,
    style: paneStyle,
  } = usePaneResize({
    storageKey: 'devops-agent:capability-list-width',
    label: '调整能力列表宽度',
    defaultWidth: 300,
    minWidth: 220,
    maxWidth: 720,
    reserve: 420,
  });

  const items = capabilities.data?.items ?? [];
  const skills = items.filter((item) => item.kind === 'skill');
  const servers = items.filter((item) => item.kind === 'mcp');
  const mcpToolNames = new Set((effective.data?.tools ?? []).map((tool) => tool.name));
  const ready = readinessMap(preflight.data);
  const toolList = schemas.data ?? [];
  const hidden = effective.data?.hidden ?? [];
  const nameOf = (id: string): string => items.find((item) => item.id === id)?.name ?? id;

  const toolEntries = toolList.map((schema) => ({
    kind: 'tool' as const,
    key: toolKey(schema),
    schema,
  }));
  const skillEntries = skills.map((item) => ({
    kind: 'skill' as const,
    key: capabilityKey(item),
    item,
  }));
  const mcpEntries = servers.map((item) => ({
    kind: 'mcp' as const,
    key: capabilityKey(item),
    item,
  }));
  const entries: CapabilityEntry[] = [...toolEntries, ...skillEntries, ...mcpEntries];
  const active = entries.find((entry) => entry.key === selectionKey(selected)) ?? entries[0] ?? null;
  const activeTitle = entryTitle(active);

  const toolNav = toolEntries.map((entry) => {
    const readiness = ready.get(entry.schema.function.name.toLowerCase());
    const missing = readiness && !readiness.available ? readiness : null;
    return (
      <NavItem
        key={entry.key}
        active={active?.key === entry.key}
        title={entry.schema.function.name}
        onSelect={() => setSelected({ kind: 'tool', name: entry.schema.function.name })}
        meta={
          <>
            {missing ? (
              <span className="cap-tag is-warn">缺 {missing.binary}</span>
            ) : (
              <span className="cap-tag is-ok">就绪</span>
            )}
            {mcpToolNames.has(entry.schema.function.name) && <span className="cap-tag">MCP</span>}
          </>
        }
      />
    );
  });

  const capabilityNav = (list: CapabilityItem[]) =>
    list.map((item) => (
      <NavItem
        key={capabilityKey(item)}
        active={active?.key === capabilityKey(item)}
        title={item.name}
        onSelect={() => setSelected({ kind: item.kind, id: item.id })}
        meta={
          <>
            <span className={`cap-tag ${healthTone(item.health)}`}>{healthLabel(item.health)}</span>
            {!item.effective && <span className="cap-tag is-warn">本会话未生效</span>}
          </>
        }
      />
    ));

  return (
    <div className="cap-page">
      <AddCapability session={session} />

      <div className="cap-split" ref={paneRef} style={paneStyle}>
        <aside className="cap-list-pane" aria-label="能力简介">
          <section className="panel cap-summary">
            <h2>本轮装备</h2>
            <p className="hint">
              模型这一轮真正能调用的东西。工具随权限档位变化，技能与 MCP 由能力中心按会话绑定启用；
              关掉某一项只影响下一轮装配。
            </p>
            <div className="cap-stats">
              <span className="cap-chip">{toolList.length} 个工具</span>
              <span className="cap-chip">{skills.length} 个技能</span>
              <span className="cap-chip">{servers.length} 个 MCP</span>
              <span className="cap-chip" title="权限档位决定内置工具集">
                {context.data?.profile_label || profile || '默认档'}
              </span>
            </div>
            {preflight.data?.missing.length ? (
              <p className="hint">
                缺依赖的工具不是「坏了」：装上可执行文件（{preflight.data.missing.join('、')}）后下一轮就会恢复。
              </p>
            ) : null}
          </section>

          <nav className="cap-nav" aria-label="能力清单">
            <NavGroup
              id="cap-group-tools"
              kind="tool"
              title="工具"
              count={toolList.length}
              empty={toolEmptyText(schemas.isLoading, schemas.isError)}
            >
              {toolNav}
            </NavGroup>

            {capabilities.isError ? (
              <p className="error-text">
                能力中心不可用（未装配或数据库未就绪），这里读不到技能与 MCP。
              </p>
            ) : (
              <>
                <NavGroup
                  id="cap-group-skills"
                  kind="skill"
                  title="技能"
                  count={skills.length}
                  empty={capabilities.isLoading ? '正在读取…' : '还没有技能。'}
                >
                  {capabilityNav(skills)}
                </NavGroup>
                <NavGroup
                  id="cap-group-mcp"
                  kind="mcp"
                  title="MCP"
                  count={servers.length}
                  empty={capabilities.isLoading ? '正在读取…' : '还没有 MCP 服务器。'}
                >
                  {capabilityNav(servers)}
                </NavGroup>
              </>
            )}
          </nav>

          {hidden.length > 0 && (
            <section className="panel cap-hidden" aria-labelledby="cap-hidden-heading">
              <h2 id="cap-hidden-heading">没进来的能力</h2>
              <div className="cap-hidden">
                <ul>
                  {hidden.map((entry) => (
                    <li key={entry.id}>
                      <span className="mono">{nameOf(entry.id)}</span>
                      <span className="cap-tag is-warn">
                        {HIDDEN_REASON[entry.reason] ?? entry.reason}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          )}
        </aside>

        <div
          className={`pane-resizer${paneResizing ? ' is-dragging' : ''}`}
          {...paneHandleProps}
        />

        <section className="panel cap-detail-pane" aria-label={activeTitle}>
          <p className="sr-only" aria-live="polite">
            当前详情：{activeTitle}
          </p>
          <DetailPane
            active={active}
            ready={ready}
            mcpToolNames={mcpToolNames}
            session={session}
          />
        </section>
      </div>
    </div>
  );
}
