/** 内置工具只读表：数据来自 `/api/tools/schema`，这里不提供启停（SPEC-0024 §3.2）。 */
import type { ToolSchema } from '../../api/client';

interface Props {
  schemas: ToolSchema[];
  loading: boolean;
  error: boolean;
}

/** 参数里最长的一段是 properties，截断展示，完整内容放进 title。 */
function briefParameters(schema: ToolSchema): string {
  const raw = JSON.stringify(schema.function.parameters ?? {});
  return raw.length > 140 ? `${raw.slice(0, 140)}…` : raw;
}

export function ToolInventory({ schemas, loading, error }: Props) {
  if (loading) return <p className="muted">正在读取工具清单…</p>;
  if (error) return <p className="error-text">工具清单读取失败。</p>;
  if (schemas.length === 0) return <p className="muted">当前档位没有可用工具。</p>;

  return (
    <section className="cap-section" aria-label="内置工具">
      <p className="hint">
        内置工具由代码装配决定，只读不可删；这里展示当前档位下模型能看到的声明。
      </p>
      <table className="data-table cap-tool-table">
        <thead>
          <tr>
            <th>名称</th>
            <th>描述</th>
            <th>参数</th>
          </tr>
        </thead>
        <tbody>
          {schemas.map((schema) => (
            <tr key={schema.function.name}>
              <td className="mono">{schema.function.name}</td>
              <td>{schema.function.description || '—'}</td>
              <td className="mono cap-params" title={JSON.stringify(schema.function.parameters ?? {})}>
                {briefParameters(schema)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
