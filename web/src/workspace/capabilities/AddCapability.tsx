/** 「添加能力」面板：MCP 表单 / 技能 zip 或路径 / 链接一键装。
 *
 * 三条路对应三个后端入口（`POST /capabilities`、`/skills/import`、`/links/import`），
 * 不合成一个万能表单：三者字段几乎不重叠，合成只会靠 `if` 拼出一堆互斥输入。
 * 默认 mode 选 MCP，因为这是唯一必须手填的一项；技能与链接都是给个地址就行。
 */

import { useState, type FormEvent } from 'react';
import {
  createMcp,
  importCapabilityLink,
  importSkill,
} from '../../api/capabilities';
import type { LinkImportItem, McpDraft } from '../../types';
import { reasonOf } from './errors';
import { useCapabilityWrite } from './hooks';

type Mode = 'mcp' | 'skill' | 'link';

const MODES: { key: Mode; label: string }[] = [
  { key: 'mcp', label: 'MCP 服务器' },
  { key: 'skill', label: '技能包' },
  { key: 'link', label: '从链接安装' },
];

interface McpForm {
  name: string;
  description: string;
  transport: McpDraft['transport'];
  placement: McpDraft['placement'];
  command: string;
  args: string;
  url: string;
  headers: string;
  env: string;
}

const EMPTY_MCP: McpForm = {
  name: '',
  description: '',
  transport: 'stdio',
  placement: 'local',
  command: '',
  args: '',
  url: '',
  headers: '',
  env: '',
};

/** `KEY=VALUE` 一行一个；值里可以有 `=`（比如 base64），只按第一个切。 */
function parsePairs(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const cut = line.indexOf('=');
    if (cut <= 0) continue;
    const key = line.slice(0, cut).trim();
    if (key) out[key] = line.slice(cut + 1).trim();
  }
  return out;
}

function toDraft(form: McpForm): McpDraft {
  const stdio = form.transport === 'stdio';
  return {
    name: form.name.trim(),
    description: form.description.trim(),
    transport: form.transport,
    placement: form.placement,
    command: stdio ? form.command.trim() : '',
    args: form.args
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean),
    url: stdio ? '' : form.url.trim(),
    headers: parsePairs(form.headers),
    env: parsePairs(form.env),
  };
}

/** 表单级预校验：只挡「必然失败」的提交，配置对不对交给后端探测。 */
function invalidOf(form: McpForm): string {
  if (!form.name.trim()) return '先给这个 MCP 起个名字';
  if (form.transport === 'stdio' && !form.command.trim()) return 'stdio 传输必须填启动命令';
  if (form.transport !== 'stdio' && !form.url.trim()) return 'http / sse 传输必须填地址';
  return '';
}

function Receipt({ items }: { items: LinkImportItem[] }) {
  const failed = items.filter((item) => item.error);
  return (
    <ul className="cap-receipt">
      {items.map((item) => (
        <li key={item.name}>
          <span className="mono">{item.name}</span>
          {item.error ? (
            <span className="cap-tag is-warn">{item.error}</span>
          ) : (
            <span className="cap-tag is-ok">已安装</span>
          )}
        </li>
      ))}
      {failed.length > 0 && (
        <li className="cap-hint">单项失败不影响其它项；改好配置后可以在卡片里重新探测。</li>
      )}
    </ul>
  );
}

export function AddCapability({ session }: { session: string | null }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Mode>('mcp');
  const [form, setForm] = useState<McpForm>(EMPTY_MCP);
  const [zip, setZip] = useState<File | null>(null);
  const [skillPath, setSkillPath] = useState('');
  const [skillPlacement, setSkillPlacement] = useState<'local' | 'opensandbox' | 'auto'>('local');
  const [link, setLink] = useState('');
  const [linkPlacement, setLinkPlacement] = useState<'auto' | 'local' | 'opensandbox'>('auto');
  const [linkEnable, setLinkEnable] = useState(true);
  const [linkSessionOnly, setLinkSessionOnly] = useState(false);
  const [hint, setHint] = useState('');
  const [receipt, setReceipt] = useState<LinkImportItem[]>([]);

  const set = (patch: Partial<McpForm>) => setForm((prev) => ({ ...prev, ...patch }));

  const mcp = useCapabilityWrite(
    () => createMcp(toDraft(form)),
    (item) =>
      item.health === 'ready'
        ? `${item.name} 已添加并探测就绪`
        : `${item.name} 已添加，但探测未通过`,
    () => setForm(EMPTY_MCP),
  );
  const skill = useCapabilityWrite(
    () =>
      zip !== null
        ? importSkill({ file: zip }, skillPlacement)
        : importSkill({ path: skillPath.trim() }, skillPlacement),
    (item) => `${item.name} 已导入`,
    () => {
      setZip(null);
      setSkillPath('');
    },
  );
  const linkInstall = useCapabilityWrite(
    () => importCapabilityLink(link.trim(), {
      placement: linkPlacement,
      enable: linkEnable,
      scope: linkSessionOnly && session ? 'session' : 'global',
      sessionId: linkSessionOnly && session ? session : undefined,
    }),
    (result) => (result.kind === 'skill' ? '技能已安装' : `MCP 已安装 ${result.items.length} 项`),
    () => setReceipt([]),
  );

  function submitMcp(event: FormEvent) {
    event.preventDefault();
    const message = invalidOf(form);
    setHint(message);
    if (!message) mcp.mutate();
  }

  function submitSkill(event: FormEvent) {
    event.preventDefault();
    if (zip === null && !skillPath.trim()) {
      setHint('选一个 zip，或填服务器上已在白名单内的目录');
      return;
    }
    setHint('');
    skill.mutate();
  }

  function submitLink(event: FormEvent) {
    event.preventDefault();
    if (!link.trim()) {
      setHint('贴一个 skill+https://…zip 或 mcp+https://…json 的链接');
      return;
    }
    setHint('');
    linkInstall.mutate(undefined, {
      onSuccess: (result) => setReceipt(result.items),
    });
  }

  return (
    <section className="panel cap-add" aria-labelledby="cap-add-heading">
      <div className="cap-add-head">
        <h2 id="cap-add-heading">添加能力</h2>
        <button
          type="button"
          className="cap-add-toggle"
          aria-expanded={open}
          aria-controls="cap-add-body"
          onClick={() => setOpen((value) => !value)}
        >
          {open ? '收起' : '添加…'}
        </button>
      </div>
      {!open && (
        <p className="hint">
          技能与 MCP 都可以在这里加；加完默认是关闭的，打开开关才进下一轮上下文。
        </p>
      )}
      {open && (
        <div id="cap-add-body">
          <div className="cap-seg" role="group" aria-label="添加类型">
            {MODES.map((item) => (
              <button
                key={item.key}
                type="button"
                aria-pressed={mode === item.key}
                className={mode === item.key ? 'is-active' : undefined}
                onClick={() => {
                  setMode(item.key);
                  setHint('');
                }}
              >
                {item.label}
              </button>
            ))}
          </div>

          {hint && <p className="error-text">{hint}</p>}

          {mode === 'mcp' && (
            <form className="cap-form" onSubmit={submitMcp}>
              <div className="cap-row">
                <label htmlFor="cap-mcp-name">名称</label>
                <input
                  id="cap-mcp-name"
                  value={form.name}
                  onChange={(event) => set({ name: event.target.value })}
                  placeholder="github"
                />
              </div>
              <div className="cap-row">
                <label htmlFor="cap-mcp-desc">说明</label>
                <input
                  id="cap-mcp-desc"
                  value={form.description}
                  onChange={(event) => set({ description: event.target.value })}
                  placeholder="（可选）它提供什么"
                />
              </div>
              <div className="cap-row">
                <label htmlFor="cap-mcp-transport">传输</label>
                <select
                  id="cap-mcp-transport"
                  value={form.transport}
                  onChange={(event) => {
                    const transport = event.target.value as McpDraft['transport'];
                    set({ transport, placement: transport === 'stdio' ? 'local' : 'remote' });
                  }}
                >
                  <option value="stdio">stdio（本机/沙箱起进程）</option>
                  <option value="http">http（远端地址）</option>
                  <option value="sse">sse（远端地址）</option>
                </select>
              </div>
              <div className="cap-row">
                <label htmlFor="cap-mcp-placement">执行位置</label>
                <select
                  id="cap-mcp-placement"
                  value={form.placement}
                  onChange={(event) => set({ placement: event.target.value as McpDraft['placement'] })}
                >
                  <option value="local">本机</option>
                  <option value="opensandbox">沙箱</option>
                  <option value="auto">自动</option>
                  <option value="remote">远端</option>
                </select>
              </div>
              {form.transport === 'stdio' ? (
                <>
                  <div className="cap-row">
                    <label htmlFor="cap-mcp-command">命令</label>
                    <input
                      id="cap-mcp-command"
                      className="mono"
                      value={form.command}
                      onChange={(event) => set({ command: event.target.value })}
                      placeholder="npx"
                    />
                  </div>
                  <div className="cap-row">
                    <label htmlFor="cap-mcp-args">参数</label>
                    <textarea
                      id="cap-mcp-args"
                      className="mono"
                      rows={3}
                      value={form.args}
                      onChange={(event) => set({ args: event.target.value })}
                      placeholder={'-y\n@modelcontextprotocol/server-filesystem\n/some/dir'}
                      aria-describedby="cap-mcp-args-hint"
                    />
                    <span className="cap-hint" id="cap-mcp-args-hint">
                      一行一个参数，不要加引号
                    </span>
                  </div>
                </>
              ) : (
                <>
                  <div className="cap-row">
                    <label htmlFor="cap-mcp-url">地址</label>
                    <input
                      id="cap-mcp-url"
                      className="mono"
                      value={form.url}
                      onChange={(event) => set({ url: event.target.value })}
                      placeholder="https://example.com/mcp"
                    />
                  </div>
                  <div className="cap-row">
                    <label htmlFor="cap-mcp-headers">请求头</label>
                    <textarea
                      id="cap-mcp-headers"
                      className="mono"
                      rows={2}
                      value={form.headers}
                      onChange={(event) => set({ headers: event.target.value })}
                      placeholder="Authorization=Bearer …"
                      aria-describedby="cap-mcp-headers-hint"
                    />
                    <span className="cap-hint" id="cap-mcp-headers-hint">
                      一行一个 KEY=VALUE；不含密钥的才适合写在这里
                    </span>
                  </div>
                </>
              )}
              {form.transport === 'stdio' && (
                <div className="cap-row">
                  <label htmlFor="cap-mcp-env">环境变量</label>
                  <textarea
                    id="cap-mcp-env"
                    className="mono"
                    rows={2}
                    value={form.env}
                    onChange={(event) => set({ env: event.target.value })}
                    placeholder="TOKEN=…"
                    aria-describedby="cap-mcp-env-hint"
                  />
                  <span className="cap-hint" id="cap-mcp-env-hint">
                    一行一个 KEY=VALUE；存的是明文，密钥请用 vault 引用
                  </span>
                </div>
              )}
              {mcp.isError && <p className="error-text">{reasonOf(mcp.error)}</p>}
              <div className="cap-form-actions">
                <button type="submit" disabled={mcp.isPending}>
                  {mcp.isPending ? '添加中…' : '添加并探测'}
                </button>
                <span className="cap-hint">探测失败也会保留记录，方便改完再试。</span>
              </div>
            </form>
          )}

          {mode === 'skill' && (
            <form className="cap-form" onSubmit={submitSkill}>
              <div className="cap-row">
                <label htmlFor="cap-skill-file">技能 zip</label>
                <input
                  id="cap-skill-file"
                  type="file"
                  accept=".zip,application/zip"
                  onChange={(event) => setZip(event.target.files?.[0] ?? null)}
                />
                <span className="cap-hint">包里要有 SKILL.md，技能名取自它的 frontmatter</span>
              </div>
              <div className="cap-row">
                <label htmlFor="cap-skill-path">或服务器路径</label>
                <input
                  id="cap-skill-path"
                  className="mono"
                  value={skillPath}
                  onChange={(event) => setSkillPath(event.target.value)}
                  placeholder="D:/skills/my-skill"
                  aria-describedby="cap-skill-path-hint"
                />
                <span className="cap-hint" id="cap-skill-path-hint">
                  只在 skill_roots 白名单内有效；与 zip 二选一，填了 zip 就忽略路径
                </span>
              </div>
              <div className="cap-row">
                <label htmlFor="cap-skill-placement">执行位置</label>
                <select
                  id="cap-skill-placement"
                  value={skillPlacement}
                  onChange={(event) =>
                    setSkillPlacement(event.target.value as 'local' | 'opensandbox' | 'auto')
                  }
                >
                  <option value="local">本机</option>
                  <option value="opensandbox">沙箱</option>
                  <option value="auto">自动</option>
                </select>
              </div>
              {skill.isError && <p className="error-text">{reasonOf(skill.error)}</p>}
              <div className="cap-form-actions">
                <button type="submit" disabled={skill.isPending}>
                  {skill.isPending ? '导入中…' : '导入技能'}
                </button>
              </div>
            </form>
          )}

          {mode === 'link' && (
            <form className="cap-form" onSubmit={submitLink}>
              <div className="cap-row">
                <label htmlFor="cap-link">链接</label>
                <input
                  id="cap-link"
                  className="mono"
                  value={link}
                  onChange={(event) => setLink(event.target.value)}
                  placeholder="skill+https://…/tool.zip 或 mcp+https://…/mcp.json"
                  aria-describedby="cap-link-hint"
                />
                <span className="cap-hint" id="cap-link-hint">
                  前缀决定类型；没有前缀时按内容猜
                </span>
              </div>
              <div className="cap-row">
                <label htmlFor="cap-link-placement">执行位置</label>
                <select
                  id="cap-link-placement"
                  value={linkPlacement}
                  onChange={(event) =>
                    setLinkPlacement(event.target.value as 'auto' | 'local' | 'opensandbox')
                  }
                >
                  <option value="auto">自动</option>
                  <option value="local">本机</option>
                  <option value="opensandbox">沙箱</option>
                </select>
              </div>
              <label className="cap-check">
                <input
                  type="checkbox"
                  checked={linkEnable}
                  onChange={(event) => setLinkEnable(event.target.checked)}
                />
                装完直接启用（要探测通过）
              </label>
              {session && (
                <label className="cap-check">
                  <input
                    type="checkbox"
                    checked={linkSessionOnly}
                    onChange={(event) => setLinkSessionOnly(event.target.checked)}
                  />
                  只给本会话用，不改全局
                </label>
              )}
              {linkInstall.isError && <p className="error-text">{reasonOf(linkInstall.error)}</p>}
              <div className="cap-form-actions">
                <button type="submit" disabled={linkInstall.isPending}>
                  {linkInstall.isPending ? '安装中…' : '安装'}
                </button>
              </div>
              {receipt.length > 0 && <Receipt items={receipt} />}
            </form>
          )}
        </div>
      )}
    </section>
  );
}
