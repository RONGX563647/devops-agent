/** 能力详情面板：技能看「装在哪、有哪些文件、说明书写了什么」，MCP 看「怎么起来的、要什么凭据、工具收什么参数」。
 *
 * 这几块数据要读磁盘（SKILL.md 正文、文件真实大小），所以只在卡片展开时按需拉，
 * 列表端点不带这些——否则每次启停都要把正文塞进响应。
 */

import type {
  CapabilityFile,
  CapabilityToolDetail,
  McpDetail,
  SkillDetail,
} from '../../types';
import { toast } from '../../components/Toast';

/** 字节数转人话；`null` 是「读不到」，不是 0。 */
export function formatBytes(size: number | null): string {
  if (size === null) return '—';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

/** 导入方式的原始值是英文枚举，界面上说人话。 */
const SOURCE_LABEL: Record<string, string> = {
  builtin: '随项目发布',
  upload: '上传技能包',
  path: '服务器目录',
  link: '链接安装',
};

async function copyPath(path: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(path);
    toast('路径已复制');
  } catch {
    toast('复制失败，请手动选中路径', 'error');
  }
}

/** 工具入参摊平成一行：名字 + 类型 + 是否必填。 */
function paramsOf(tool: CapabilityToolDetail) {
  const properties = tool.input_schema?.properties ?? {};
  const required = new Set(tool.input_schema?.required ?? []);
  return Object.entries(properties).map(([name, schema]) => ({
    name,
    type: schema?.type ?? 'any',
    required: required.has(name),
    description: schema?.description ?? '',
  }));
}

export function ToolList({ tools }: { tools: CapabilityToolDetail[] }) {
  return (
    <ul className="cap-tool-list">
      {tools.map((tool) => {
        const params = paramsOf(tool);
        return (
          <li key={tool.name}>
            <span className="mono">{tool.exposed || tool.name}</span>
            {!tool.read_only && <span className="cap-tag is-warn">写</span>}
            <span className="cap-desc">{tool.description || '（无说明）'}</span>
            {params.length > 0 && (
              <ul className="cap-params">
                {params.map((param) => (
                  <li key={param.name}>
                    <span className="mono">{param.name}</span>
                    <span className="cap-param-type">{param.type}</span>
                    {param.required && <span className="cap-tag is-warn">必填</span>}
                    {param.description && <span className="cap-hint">{param.description}</span>}
                  </li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function FileRow({ file }: { file: CapabilityFile }) {
  return (
    <tr>
      <td className="mono">{file.path}</td>
      <td>{formatBytes(file.size)}</td>
    </tr>
  );
}

export function SkillPanel({ detail }: { detail: SkillDetail | null | undefined }) {
  // 旧后端 / 缓存响应可能没有 `detail` 块：这里不能直接读 `detail.local_path`，
  // 否则一个字段缺失会把整页打成错误边界。
  if (!detail) {
    return <p className="cap-hint">详情暂不可用：请重试，或确认后端已更新到最新版本。</p>;
  }
  return (
    <>
      <dl className="cap-kv">
        <dt>宿主目录</dt>
        <dd className="cap-path">
          <span className="mono">{detail.local_path || '—'}</span>
          {detail.local_path && (
            <button type="button" onClick={() => void copyPath(detail.local_path)}>
              复制
            </button>
          )}
        </dd>
        <dt>入口</dt>
        <dd className="mono">{detail.entry}</dd>
        <dt>导入方式</dt>
        <dd>{SOURCE_LABEL[detail.source] ?? (detail.source || '—')}</dd>
        <dt>依赖工具</dt>
        <dd>
          {detail.required_tools.length === 0 ? (
            '无'
          ) : (
            <span className="cap-tags">
              {detail.required_tools.map((name) => (
                <span key={name} className="cap-tag">
                  {name}
                </span>
              ))}
            </span>
          )}
        </dd>
        {detail.has_scripts && (
          <>
            <dt>脚本</dt>
            <dd className="cap-state is-warn">包含可执行脚本；技能只读取说明书，不会自动运行</dd>
          </>
        )}
      </dl>

      <h3 className="cap-sub">文件（{detail.files.length}）</h3>
      {detail.files.length === 0 ? (
        <p className="cap-hint">没有文件清单：内置技能未记录 manifest，或目录已被移走。</p>
      ) : (
        <div
          className="table-scroll cap-file-wrap"
          tabIndex={0}
          role="region"
          aria-label="技能文件清单"
        >
          <table className="data-table cap-file-table">
            <thead>
              <tr>
                <th scope="col">文件</th>
                <th scope="col">大小</th>
              </tr>
            </thead>
            <tbody>
              {detail.files.map((file) => (
                <FileRow key={file.path} file={file} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3 className="cap-sub">{detail.entry}</h3>
      {detail.readable ? (
        <>
          <pre className="cap-doc">{detail.content}</pre>
          {detail.content_truncated && (
            <p className="cap-hint">正文超过 24 KB，这里只显示前 24 KB；完整内容看宿主目录。</p>
          )}
        </>
      ) : (
        <p className="cap-hint">
          读不到 {detail.entry}：文件可能已被移走，或技能放在沙箱里（宿主侧只有登记信息）。
        </p>
      )}
    </>
  );
}

export function McpPanel({
  detail,
  tools,
}: {
  detail: McpDetail | null | undefined;
  tools: CapabilityToolDetail[];
}) {
  if (!detail) {
    return <p className="cap-hint">详情暂不可用：请重试，或确认后端已更新到最新版本。</p>;
  }
  const commandLine = [detail.command, ...detail.args].filter(Boolean).join(' ');
  return (
    <>
      <dl className="cap-kv">
        {detail.url ? (
          <>
            <dt>地址</dt>
            <dd className="mono cap-wrap">{detail.url}</dd>
          </>
        ) : (
          <>
            <dt>启动命令</dt>
            <dd className="mono cap-wrap">{commandLine || '—'}</dd>
          </>
        )}
        <dt>环境变量</dt>
        <dd>
          {detail.env_keys.length === 0 ? (
            '无'
          ) : (
            <span className="cap-tags">
              {detail.env_keys.map((key) => (
                <span key={key} className="cap-tag mono" title="值保存在密钥库，界面不回显">
                  {key}
                </span>
              ))}
            </span>
          )}
        </dd>
        {detail.header_keys.length > 0 && (
          <>
            <dt>请求头</dt>
            <dd>
              <span className="cap-tags">
                {detail.header_keys.map((key) => (
                  <span key={key} className="cap-tag mono" title="值保存在密钥库，界面不回显">
                    {key}
                  </span>
                ))}
              </span>
            </dd>
          </>
        )}
      </dl>

      <h3 className="cap-sub">工具（{tools.length}）</h3>
      {tools.length === 0 ? (
        <p className="cap-hint">还没探测到工具：点下面的「重新探测」看能不能起来。</p>
      ) : (
        <ToolList tools={tools} />
      )}
    </>
  );
}
