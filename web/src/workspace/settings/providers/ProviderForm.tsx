/**
 * 网关表单（SPEC-0022 §6）：密钥可以直填，但只会落进本地 `.env`。
 *
 * 为什么不是只收「环境变量名」：用户手里通常是一把刚申请下来的密钥，让他先去
 * 部署环境 export 一个变量再回来填名字，等于把这功能锁给运维。折中是**界面收
 * 密钥 → 写本地 `.env`（已 gitignore）→ `providers.yaml` 只留 `env:NAME`**。
 * 「测试连接」用同一份草稿打一次上游，保存前就知道地址与 key 通不通。
 *
 * 校验分工：这里只做形状提示（少一次往返），服务端仍是唯一裁判。
 */
import { useState } from 'react';
import { ApiError } from '../../../api/client';
import { createProvider, probeProvider, updateProvider } from '../../../api/client';
import type { CatalogKind, ProviderDraft, ProviderProbeResult } from '../../../types';

const DISCOVER_LABEL: Record<string, string> = {
  models: '从网关 /models 自动发现',
  manual: '手写模型清单',
  off: '离线（只用内置卡）',
};

type KeySource = 'secret' | 'env' | 'none';

/** 与 `model/catalog/keyref.py` 的 ENV_NAME 同规则；只用于即时提示。 */
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const MIN_SECRET = 8;

interface Props {
  initial: ProviderDraft;
  isNew: boolean;
  version: string;
  kinds: CatalogKind[];
  onCancel: () => void;
  onSaved: (message: string) => void;
}

/** 服务端的 code → 一句人话。未识别的码不吞掉，原样带上。 */
function messageOf(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return error instanceof Error ? error.message : '保存失败';
  }
  const detail = error.detail as { code?: string; reason?: string; available?: string[] } | null;
  switch (detail?.code) {
    case 'providers_version_conflict':
      return '文件已被别处改过。刷新页面看到最新内容后再改。';
    case 'duplicate_id':
      return '这个 id 已经存在，换一个。';
    case 'invalid_default':
      return detail.reason ?? '默认网关必须存在于列表里。';
    case 'version_required':
      return '缺少版本号：刷新页面重试。';
    case 'env_file_unwritable':
      return `${detail.reason ?? '本地 .env 不可写'}。`;
    default:
      return detail?.reason ? `${detail.reason}` : error.message;
  }
}

/** 探活结果 → 一句能照着动作的话。 */
function probeText(result: ProviderProbeResult): string {
  const ms = `${result.latency_ms}ms`;
  switch (result.code) {
    case 'ok': {
      const sample = result.sample.slice(0, 3).join(', ');
      return `连接成功 · ${result.total} 个模型 · ${ms}${sample ? ` · 例如 ${sample}` : ''}`;
    }
    case 'empty':
      return `连上了，但网关没有返回模型（${ms}）：改用「手写模型清单」或「离线」。`;
    case 'unauthorized':
      return `密钥被拒（HTTP ${result.http_status}）：换一把，或检查变量名指向的值（${ms}）。`;
    case 'unsupported':
      return `这个网关没有 /models 端点（HTTP ${result.http_status}）：把「模型来源」改成手写清单或离线（${ms}）。`;
    case 'rate_limited':
      return `被网关限流（HTTP ${result.http_status}）：稍等再试（${ms}）。`;
    case 'unavailable':
      return `连不上：地址、端口或网络不对（${ms}）。`;
    case 'malformed':
      return `返回的不是模型列表（HTTP ${result.http_status}）：地址可能少了 /v1（${ms}）。`;
    case 'not_configured':
      return '还没有可用的密钥：填上再试。';
    default:
      return `结果 ${result.code}（${ms}）。`;
  }
}

/** 网关 id → `.env` 里的变量名，与后端 `keyref.env_name_for` 同规则。 */
function envNameFor(id: string): string {
  const slug = (id || 'provider')
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .toUpperCase();
  return `DEVOPS_AGENT_KEY_${slug || 'PROVIDER'}`.slice(0, 64).replace(/_+$/, '');
}

/** 编辑已有网关时，从 `api_key_ref` 反推「密钥来源」，省得用户重新选一次。 */
function sourceOf(draft: ProviderDraft, isNew: boolean): KeySource {
  const ref = draft.api_key_ref.trim();
  if (ref === 'none') return 'none';
  if (ref) return 'env';
  return isNew ? 'secret' : 'env';
}

function keyProblemOf(untouched: boolean, source: KeySource, keyText: string): string {
  if (untouched || source === 'none') return '';
  const text = keyText.trim();
  if (source === 'env') {
    if (!text) return '填变量名；手里是密钥就切到「直接填密钥」。';
    if (!ENV_NAME.test(text)) return '变量名只能是字母、数字、下划线，且不以数字开头。';
    return '';
  }
  if (text.length < MIN_SECRET) return `密钥太短（至少 ${MIN_SECRET} 个字符）。`;
  if (/\s/.test(text)) return '密钥里不能有空格或换行：粘贴时多带了字符。';
  return '';
}

function hintOf(source: KeySource, providerId: string): string {
  if (source === 'none') {
    return '不需要认证的网关（例如本机 Ollama）。与「忘了填」区分开：这个会照样去打上游。';
  }
  if (source === 'env') {
    return '只填变量名（服务端拼成 env:NAME）。部署环境里要有这个变量，值由运维注入。';
  }
  return `保存时写进本地 .env（不会进 git），变量名 ${envNameFor(providerId)}；providers.yaml 只留变量名。`;
}

function keyPlaceholder(source: KeySource, untouched: boolean): string {
  if (source === 'env') return '例如 DASHSCOPE_API_KEY';
  if (untouched) return '已保存一把密钥；要换就粘贴新的';
  return '粘贴密钥，例如 sk-… 或 wbk_…';
}

export function ProviderForm({ initial, isNew, version, kinds, onCancel, onSaved }: Props) {
  const [draft, setDraft] = useState<ProviderDraft>(initial);
  const [keySource, setKeySource] = useState<KeySource>(() => sourceOf(initial, isNew));
  const [keyText, setKeyText] = useState(() => initial.api_key_ref.replace(/^env:/, ''));
  const [error, setError] = useState<{ field: 'key' | 'form'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [probe, setProbe] = useState({ running: false, ok: true, text: '' });

  function set<K extends keyof ProviderDraft>(key: K, value: ProviderDraft[K]) {
    setDraft((prev) => ({ ...prev, [key]: value }));
    setError(null);
  }

  /** 没动过密钥就沿用已保存的引用：「留空」不该把已经配好的 key 抹掉。 */
  const untouched = !keyText.trim() && !isNew && Boolean(initial.api_key_ref);

  function keyPayload(): { api_key_ref: string; api_key_source: string } {
    if (untouched) return { api_key_ref: initial.api_key_ref, api_key_source: 'auto' };
    if (keySource === 'none') return { api_key_ref: 'none', api_key_source: 'none' };
    return { api_key_ref: keyText.trim(), api_key_source: keySource };
  }

  function keyProblem(): string {
    return keyProblemOf(untouched, keySource, keyText);
  }

  function pickSource(next: KeySource) {
    setKeySource(next);
    setError(null);
    setProbe((prev) => ({ ...prev, text: '' }));
  }

  function changeKey(next: string) {
    setKeyText(next);
    setError(null);
    // 粘进来的是密钥就不可能同时是变量名：把来源切过去，别让人卡在
    // 「不像环境变量名」这种死路上 —— 这正是当初那个 bug 的形状。
    const text = next.trim();
    if (keySource === 'env' && text && text !== 'none' && !ENV_NAME.test(text)) {
      setKeySource('secret');
    }
  }

  async function submit() {
    const problem = keyProblem();
    if (problem) {
      setError({ field: 'key', text: problem });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const body = {
        provider: { ...draft, ...keyPayload() },
        expected_version: version,
      };
      const result = isNew ? await createProvider(body) : await updateProvider(draft.id, body);
      const where = result.key_env
        ? `，密钥存到 .env 的 ${result.key_env}（providers.yaml 只留变量名）`
        : '';
      onSaved(`${isNew ? '已新增网关' : '已更新网关'} ${draft.id}${where}`);
    } catch (err) {
      setError({ field: 'form', text: messageOf(err) });
    } finally {
      setBusy(false);
    }
  }

  async function runProbe() {
    setProbe({ running: true, ok: true, text: '' });
    try {
      const result = await probeProvider({
        kind: draft.kind,
        base_url: draft.base_url.trim(),
        discover: draft.discover,
        ...keyPayload(),
      });
      setProbe({
        running: false,
        ok: result.code === 'ok' || result.code === 'empty',
        text: probeText(result),
      });
    } catch (err) {
      setProbe({ running: false, ok: false, text: messageOf(err) });
    }
  }

  const keyError = error?.field === 'key' ? error.text : '';
  const hint = hintOf(keySource, draft.id);

  return (
    <form
      className="prov-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <h3 className="prov-form-title">{isNew ? '新增网关' : `编辑 ${draft.id}`}</h3>

      <div className="prov-grid">
        <label className="prov-field">
          <span>id</span>
          <input
            className="mc-input mono"
            value={draft.id}
            disabled={!isNew}
            required
            pattern="[a-z0-9][a-z0-9_-]{1,31}"
            title="小写字母/数字/下划线/中划线，2–32 字符；保存后不可改名"
            onChange={(event) => set('id', event.target.value)}
          />
          <small>{isNew ? '保存后不可改名：会话里存的是这个 id' : 'id 不可改：改名等于删了重建'}</small>
        </label>

        <label className="prov-field">
          <span>显示名</span>
          <input
            className="mc-input"
            value={draft.label}
            placeholder="例如 内网 vLLM"
            onChange={(event) => set('label', event.target.value)}
          />
        </label>

        <label className="prov-field">
          <span>协议</span>
          <select
            className="mc-input"
            value={draft.kind}
            onChange={(event) => set('kind', event.target.value)}
          >
            {kinds.length === 0 && <option value={draft.kind}>{draft.kind}</option>}
            {kinds.map((item) => (
              <option key={item.kind} value={item.kind}>
                {item.kind} · {item.family}
              </option>
            ))}
          </select>
        </label>

        <label className="prov-field">
          <span>模型来源</span>
          <select
            className="mc-input"
            value={draft.discover}
            onChange={(event) => set('discover', event.target.value)}
          >
            {Object.entries(DISCOVER_LABEL).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>

        <label className="prov-field prov-field-wide">
          <span>base_url</span>
          <input
            className="mc-input mono"
            value={draft.base_url}
            placeholder="https://…/v1；明文 http 只允许 127.0.0.1"
            onChange={(event) => set('base_url', event.target.value)}
          />
        </label>

        <fieldset className="prov-key prov-field-wide">
          <legend>密钥</legend>
          <div className="prov-key-opts">
            {(
              [
                ['secret', '直接填密钥'],
                ['env', '环境变量名'],
                ['none', '不需要认证'],
              ] as const
            ).map(([value, text]) => (
              <label className="prov-radio" key={value}>
                <input
                  type="radio"
                  name="key-source"
                  value={value}
                  checked={keySource === value}
                  onChange={() => pickSource(value)}
                />
                {text}
              </label>
            ))}
          </div>

          {keySource !== 'none' && (
            <>
              <label className="prov-key-label" htmlFor="prov-key">
                {keySource === 'env' ? '变量名' : '密钥'}
              </label>
              <input
                id="prov-key"
                className={`mc-input mono${keyError ? ' is-invalid' : ''}`}
                value={keyText}
                type={keySource === 'secret' ? 'password' : 'text'}
                autoComplete={keySource === 'secret' ? 'new-password' : 'off'}
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                aria-invalid={Boolean(keyError)}
                aria-describedby={keyError ? 'prov-key-hint prov-key-error' : 'prov-key-hint'}
                placeholder={keyPlaceholder(keySource, untouched)}
                onChange={(event) => changeKey(event.target.value)}
              />
            </>
          )}
          <small id="prov-key-hint">{hint}</small>
          {keyError && (
            <p className="prov-error" id="prov-key-error" role="alert">
              {keyError}
            </p>
          )}
        </fieldset>
      </div>

      {probe.text && (
        <p className={`prov-probe${probe.ok ? ' is-ok' : ' is-bad'}`} role="status">
          {probe.text}
        </p>
      )}

      {error?.field === 'form' && (
        <p className="prov-error" role="alert">
          {error.text}
        </p>
      )}

      <div className="cfg-actions">
        <button type="button" className="ghost-btn" onClick={onCancel}>
          取消
        </button>
        <button
          type="button"
          className="ghost-btn"
          disabled={probe.running || !draft.base_url.trim()}
          onClick={() => void runProbe()}
        >
          {probe.running ? '测试中…' : '测试连接'}
        </button>
        <button type="submit" className="primary-btn" disabled={busy}>
          {busy ? '保存中…' : '保存到 providers.yaml'}
        </button>
      </div>
    </form>
  );
}
