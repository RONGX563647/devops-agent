/** 会话能力页：这一轮模型真正挂上的工具、技能与 MCP，以及没挂上的原因。
 *
 * 三块内容的来源不同，别混成一个「能力列表」：
 * - 工具来自框架装配（`/api/tools/schema`，带 session 时已合并就绪的 MCP 工具），
 *   这里只补「依赖装没装」——声明存在与真能跑是两件事；
 * - 技能与 MCP 来自能力中心，`effective` 由三重闸门（绑定 / 健康 / 档位）算出来。
 *
 * 这一页也能改：添加、全局启停、会话级覆盖、重新探测与删除。开关是悲观更新
 * （`enable` 先探测成功才落库），因为「显示开着但其实跑不起来」比「慢一点」更糟。
 */

import { useQuery } from '@tanstack/react-query';
import { fetchContext, fetchToolSchemas, type ToolSchema } from '../api/client';
import {
  fetchCapabilities,
  fetchEffectiveCapabilities,
  fetchToolPreflight,
} from '../api/capabilities';
import type { CapabilityItem, ToolPreflight, ToolReadiness } from '../types';
import { AddCapability } from './capabilities/AddCapability';
import { CapabilityCard } from './capabilities/CapabilityCard';

/** 三重闸门的三种未通过原因；未知值原样透出，不假装成「未启用」。 */
const HIDDEN_REASON: Record<string, string> = {
  disabled: '本会话未打开',
  unhealthy: '探测未就绪',
  permission: '当前权限档不允许',
};

/** 依赖表按工具名小写对齐：schema 里是 `Bash`，预检里可能写成 `bash`。 */
function readinessMap(preflight: ToolPreflight | undefined): Map<string, ToolReadiness> {
  const map = new Map<string, ToolReadiness>();
  for (const item of preflight?.tools ?? []) map.set(item.tool.toLowerCase(), item);
  return map;
}

function ToolRow({
  schema,
  ready,
  fromMcp,
}: {
  schema: ToolSchema;
  ready: ToolReadiness | undefined;
  fromMcp: boolean;
}) {
  const name = schema.function.name;
  const missing = ready && !ready.available ? ready : null;
  return (
    <tr>
      <td className="mono">{name}</td>
      <td className="cap-desc">
        {schema.function.description || '（无说明）'}
        {fromMcp && <span className="badge cap-badge">MCP</span>}
      </td>
      <td>
        {missing ? (
          <span className="cap-state is-warn">
            缺 {missing.binary}
            <span className="cap-hint">{missing.install_hint}</span>
          </span>
        ) : (
          <span className="cap-state is-ok">就绪</span>
        )}
      </td>
    </tr>
  );
}

function CapabilitySection({
  kind,
  heading,
  items,
  session,
  empty,
}: {
  kind: 'skill' | 'mcp';
  heading: string;
  items: CapabilityItem[];
  session: string | null;
  empty: string;
}) {
  const id = `cap-${kind}-heading`;
  return (
    <section className="panel" aria-labelledby={id}>
      <h2 id={id}>{heading}</h2>
      {items.length === 0 && <p className="muted">{empty}</p>}
      <div className="cap-list">
        {items.map((item) => (
          <CapabilityCard key={item.id} item={item} effective={item.effective} session={session} />
        ))}
      </div>
    </section>
  );
}

export function CapabilityTab({ session }: { session: string | null }) {
  // 档位决定内置工具集：不传就看不出「为什么这轮没有 Write」。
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

  const items = capabilities.data?.items ?? [];
  const skills = items.filter((item) => item.kind === 'skill');
  const servers = items.filter((item) => item.kind === 'mcp');
  const mcpToolNames = new Set((effective.data?.tools ?? []).map((tool) => tool.name));
  const ready = readinessMap(preflight.data);
  const toolList = schemas.data ?? [];
  const hidden = effective.data?.hidden ?? [];
  const nameOf = (id: string): string => items.find((item) => item.id === id)?.name ?? id;

  return (
    <div className="cap-page">
      <section className="panel">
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
      </section>

      <AddCapability session={session} />

      <div className="cap-columns">
        <div className="cap-col cap-col-main">
          <section className="panel" aria-labelledby="cap-tools-heading">
            <h2 id="cap-tools-heading">工具</h2>
            {schemas.isError && <p className="error-text">工具清单读取失败。</p>}
            {!schemas.isError && toolList.length === 0 && (
              <p className="muted">{schemas.isLoading ? '正在读取…' : '这个档位下没有可用工具。'}</p>
            )}
            {toolList.length > 0 && (
              <div className="table-scroll" tabIndex={0} role="region" aria-label="本轮可用工具">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>工具</th>
                      <th>说明</th>
                      <th>依赖</th>
                    </tr>
                  </thead>
                  <tbody>
                    {toolList.map((schema) => (
                      <ToolRow
                        key={schema.function.name}
                        schema={schema}
                        ready={ready.get(schema.function.name.toLowerCase())}
                        fromMcp={mcpToolNames.has(schema.function.name)}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {preflight.data?.missing.length ? (
              <p className="hint">
                缺依赖的工具不是「坏了」：装上可执行文件（{preflight.data.missing.join('、')}）后下一轮就会恢复。
              </p>
            ) : null}
          </section>
        </div>

        <div className="cap-col cap-col-aside">
          {capabilities.isError ? (
            <section className="panel" aria-labelledby="cap-skills-heading">
              <h2 id="cap-skills-heading">技能与 MCP</h2>
              <p className="error-text">
                能力中心不可用（未装配或数据库未就绪），这里读不到技能与 MCP，也加不了新的。
              </p>
            </section>
          ) : (
            <>
              <CapabilitySection
                kind="skill"
                heading="技能"
                items={skills}
                session={session}
                empty={capabilities.isLoading ? '正在读取…' : '还没有技能。'}
              />
              <CapabilitySection
                kind="mcp"
                heading="MCP"
                items={servers}
                session={session}
                empty={
                  capabilities.isLoading
                    ? '正在读取…'
                    : '还没有 MCP 服务器；上面可以添加，或用链接安装。'
                }
              />
            </>
          )}

          {hidden.length > 0 && (
            <section className="panel" aria-labelledby="cap-hidden-heading">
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
        </div>
      </div>
    </div>
  );
}
