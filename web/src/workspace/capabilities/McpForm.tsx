/** 新增 / 编辑 MCP：传输条件渲染 + 「测试连接成功才允许保存」。
 *
 * 新增没有 id，无法单独探测，所以「测试连接」先落库再探测：
 * 探测失败不丢表单内容，用户改完可以原地重试（SPEC-0024 §5.3）。
 */
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import {
  createCapability,
  probeCapability,
  updateCapability,
} from '../../api/capabilities';
import type {
  CapabilityDraft,
  CapabilityItem,
  CapabilityPlacement,
  CapabilityTransport,
  ProbeTool,
} from '../../types/capability';

interface Props {
  initial?: CapabilityItem | null;
  onSaved: (item: CapabilityItem) => void;
  onCancel: () => void;
}

interface Pair {
  key: string;
  value: string;
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败';
}

function splitArgs(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

function pairsToObject(rows: Pair[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const row of rows) {
    const key = row.key.trim();
    if (key) out[key] = row.value;
  }
  return out;
}

/** 编辑时服务端只回传 `vault://` 或 `***`；掩码值不回填，避免把占位符当密钥保存。 */
function refsToRows(refs?: Record<string, string>): Pair[] {
  return Object.entries(refs ?? {}).map(([key, value]) => ({
    key,
    value: value.startsWith('vault://') ? value : '',
  }));
}

function PairEditor({
  legend,
  label,
  rows,
  onChange,
}: {
  legend: string;
  label: string;
  rows: Pair[];
  onChange: (rows: Pair[]) => void;
}) {
  const uid = useId();
  return (
    <fieldset className="cap-fieldset">
      <legend>{legend}</legend>
      {rows.length === 0 && <p className="cap-hint">暂无，可点「添加」新增一行。</p>}
      {rows.map((row, index) => (
        <div className="cap-pair-row" key={`${uid}-${index}`}>
          <label className="visually-hidden" htmlFor={`${uid}-key-${index}`}>
            {label}名 {index + 1}
          </label>
          <input
            id={`${uid}-key-${index}`}
            className="cap-pair-key"
            placeholder="键"
            value={row.key}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              const next = [...rows];
              next[index] = { ...row, key: event.target.value };
              onChange(next);
            }}
          />
          <label className="visually-hidden" htmlFor={`${uid}-val-${index}`}>
            {label}值 {index + 1}
          </label>
          <input
            id={`${uid}-val-${index}`}
            className="cap-pair-value mono"
            placeholder="明文或 vault://引用"
            value={row.value}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              const next = [...rows];
              next[index] = { ...row, value: event.target.value };
              onChange(next);
            }}
          />
          <button
            type="button"
            className="ghost-btn"
            aria-label={`删除${label} ${row.key || index + 1}`}
            onClick={() => onChange(rows.filter((_, position) => position !== index))}
          >
            删除
          </button>
        </div>
      ))}
      <button type="button" className="ghost-btn" onClick={() => onChange([...rows, { key: '', value: '' }])}>
        添加{label}
      </button>
    </fieldset>
  );
}

const PLACEMENTS: { value: CapabilityPlacement; label: string }[] = [
  { value: 'local', label: '本机' },
  { value: 'opensandbox', label: '沙箱' },
  { value: 'auto', label: '自动' },
];

const TRANSPORTS: CapabilityTransport[] = ['stdio', 'http', 'sse'];

export function McpForm({ initial = null, onSaved, onCancel }: Props) {
  const uid = useId();
  const [name, setName] = useState(initial?.name ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [transport, setTransport] = useState<CapabilityTransport>(
    initial?.transport ?? 'stdio',
  );
  const [placement, setPlacement] = useState<CapabilityPlacement>(
    initial && initial.placement !== 'remote' ? initial.placement : 'local',
  );
  const [command, setCommand] = useState(initial?.spec.command ?? '');
  const [argsText, setArgsText] = useState((initial?.spec.args ?? []).join('\n'));
  const [url, setUrl] = useState(initial?.spec.url ?? '');
  const [env, setEnv] = useState<Pair[]>(() => refsToRows(initial?.spec.env_refs));
  const [headers, setHeaders] = useState<Pair[]>(() => refsToRows(initial?.spec.header_refs));
  const [workingId, setWorkingId] = useState<string | null>(initial?.id ?? null);
  const [probed, setProbed] = useState<string | null>(null);
  const [tools, setTools] = useState<ProbeTool[]>([]);
  const [probing, setProbing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [invalid, setInvalid] = useState<Record<string, string>>({});

  const remote = transport !== 'stdio';

  /** 当前表单对应的请求体；比较签名即可判断「探测之后的改动」。 */
  function currentDraft(): CapabilityDraft {
    const base = {
      name: name.trim(),
      description: description.trim(),
      transport,
    };
    if (remote) {
      return { ...base, placement: 'remote', url: url.trim(), headers: pairsToObject(headers) };
    }
    return {
      ...base,
      placement,
      command: command.trim(),
      args: splitArgs(argsText),
      env: pairsToObject(env),
    };
  }

  const signature = JSON.stringify(currentDraft());
  const canSave = probed !== null && probed === signature && !probing && !saving;

  function validate(): Record<string, string> {
    const problems: Record<string, string> = {};
    if (!name.trim()) problems.name = '名称不能为空';
    else if (!/^[a-z0-9-]+$/.test(name.trim()))
      problems.name = '只能使用小写字母、数字和短横线';
    if (!remote && !command.trim()) problems.command = 'stdio 传输必须填写命令';
    if (remote && !/^https?:\/\/\S+/i.test(url.trim()))
      problems.url = '请填写 http:// 或 https:// 开头的 URL';
    return problems;
  }

  /** 先落库再探测：新增必须先拿到 id。 */
  async function testConnection() {
    const problems = validate();
    setInvalid(problems);
    if (Object.keys(problems).length > 0) return;
    const snapshot = signature;
    setError('');
    setTools([]);
    setProbing(true);
    try {
      const saved = workingId
        ? await updateCapability(workingId, currentDraft())
        : await createCapability(currentDraft());
      setWorkingId(saved.id);
      const result = await probeCapability(saved.id);
      setTools(result.tools);
      setProbed(snapshot);
    } catch (err) {
      setProbed(null);
      setError(describe(err));
    } finally {
      setProbing(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave) return;
    setSaving(true);
    setError('');
    try {
      const saved = workingId
        ? await updateCapability(workingId, currentDraft())
        : await createCapability(currentDraft());
      onSaved(saved);
    } catch (err) {
      setError(describe(err));
    } finally {
      setSaving(false);
    }
  }

  const plainSecret = [...env, ...headers].some((row) =>
    /^(sk-|ghp_|gho_|xox[bp]-)/.test(row.value.trim()),
  );

  return (
    <form className="cap-form" onSubmit={(event) => void save(event)} aria-labelledby={`${uid}-title`}>
      <h2 id={`${uid}-title`}>{initial ? `编辑 ${initial.name}` : '新增 MCP'}</h2>

      <div className="cap-field">
        <label htmlFor={`${uid}-name`}>名称</label>
        <input
          id={`${uid}-name`}
          value={name}
          required
          autoComplete="off"
          spellCheck={false}
          aria-invalid={Boolean(invalid.name)}
          aria-describedby={invalid.name ? `${uid}-name-error` : `${uid}-name-hint`}
          onChange={(event) => setName(event.target.value)}
        />
        {invalid.name ? (
          <span className="cap-field-error" id={`${uid}-name-error`}>
            {invalid.name}
          </span>
        ) : (
          <span className="cap-hint" id={`${uid}-name-hint`}>
            小写字母、数字与短横线，必须唯一。
          </span>
        )}
      </div>

      <div className="cap-field">
        <label htmlFor={`${uid}-desc`}>描述</label>
        <input
          id={`${uid}-desc`}
          value={description}
          autoComplete="off"
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>

      <fieldset className="cap-fieldset">
        <legend>传输</legend>
        <div className="cap-radio-row">
          {TRANSPORTS.map((option) => (
            <label key={option} className="cap-radio">
              <input
                type="radio"
                name={`${uid}-transport`}
                value={option}
                checked={transport === option}
                onChange={() => setTransport(option)}
              />
              <span className="mono">{option}</span>
            </label>
          ))}
        </div>
      </fieldset>

      {remote ? (
        <>
          <div className="cap-field">
            <label htmlFor={`${uid}-url`}>URL</label>
            <input
              id={`${uid}-url`}
              value={url}
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={Boolean(invalid.url)}
              aria-describedby={invalid.url ? `${uid}-url-error` : `${uid}-url-hint`}
              onChange={(event) => setUrl(event.target.value)}
            />
            {invalid.url ? (
              <span className="cap-field-error" id={`${uid}-url-error`}>
                {invalid.url}
              </span>
            ) : (
              <span className="cap-hint" id={`${uid}-url-hint`}>
                {transport} 传输直接连远程服务，没有执行位置选项。
              </span>
            )}
          </div>
          <PairEditor legend="请求头" label="请求头" rows={headers} onChange={setHeaders} />
        </>
      ) : (
        <>
          <div className="cap-field">
            <label htmlFor={`${uid}-command`}>命令</label>
            <input
              id={`${uid}-command`}
              value={command}
              autoComplete="off"
              spellCheck={false}
              placeholder="npx"
              aria-invalid={Boolean(invalid.command)}
              aria-describedby={invalid.command ? `${uid}-command-error` : undefined}
              onChange={(event) => setCommand(event.target.value)}
            />
            {invalid.command ? (
              <span className="cap-field-error" id={`${uid}-command-error`}>
                {invalid.command}
              </span>
            ) : (
              <span className="cap-hint">将在所选执行面按 argv 启动，不经过 shell。</span>
            )}
          </div>
          <div className="cap-field">
            <label htmlFor={`${uid}-args`}>参数</label>
            <textarea
              id={`${uid}-args`}
              value={argsText}
              rows={3}
              spellCheck={false}
              placeholder={'-y\n@modelcontextprotocol/server-github'}
              onChange={(event) => setArgsText(event.target.value)}
            />
            <span className="cap-hint">每行一个参数。</span>
          </div>
          <PairEditor legend="环境变量" label="环境变量" rows={env} onChange={setEnv} />
          <fieldset className="cap-fieldset">
            <legend>执行位置</legend>
            <div className="cap-radio-row">
              {PLACEMENTS.map((option) => (
                <label key={option.value} className="cap-radio">
                  <input
                    type="radio"
                    name={`${uid}-placement`}
                    value={option.value}
                    checked={placement === option.value}
                    onChange={() => setPlacement(option.value)}
                  />
                  <span>{option.label}</span>
                </label>
              ))}
            </div>
            <span className="cap-hint">
              选沙箱时探测与进程都在沙箱内；沙箱不可用会直接失败，不会回落到宿主。
            </span>
          </fieldset>
        </>
      )}

      {plainSecret && (
        <p className="cap-hint is-warn" role="note">
          疑似明文密钥：建议改成 <code className="mono">vault://名字</code> 引用。
        </p>
      )}

      <div className="cap-probe">
        <button
          type="button"
          className="ghost-btn"
          disabled={probing || saving}
          onClick={() => void testConnection()}
        >
          {probing ? '测试中…' : initial ? '测试连接' : '创建并测试连接'}
        </button>
        <span className="cap-hint" role="status">
          {canSave ? '探测成功，可以保存。' : '保存前必须测试连接成功。'}
        </span>
      </div>

      {tools.length > 0 && (
        <ul className="cap-probe-tools" aria-label="探测到的工具">
          {tools.map((tool) => (
            <li key={tool.name}>
              <span className="mono">{tool.name}</span>
              <span className="cap-badge">{tool.read_only ? '只读' : '写'}</span>
              <span className="muted">{tool.description || '—'}</span>
            </li>
          ))}
        </ul>
      )}

      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}

      <div className="cap-form-actions">
        <button type="button" className="ghost-btn" onClick={onCancel} disabled={saving}>
          取消
        </button>
        <button type="submit" className="primary-btn" disabled={!canSave}>
          {saving ? '保存中…' : '保存'}
        </button>
      </div>
    </form>
  );
}
