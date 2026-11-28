/** 链接一键导入：技能 zip 或 MCP 配置 JSON（SPEC-0025）。
 *
 * 导入本身由后端完成探测与启停；这里只负责收集链接、展示逐项结果。
 * 链接必须 HTTPS；错误逐项展示，不把「部分成功」说成全部成功。
 */
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { importCapabilityLink } from '../../api/capabilities';
import type { LinkInstallItem, LinkInstallResult } from '../../types/capability';

interface Props {
  onImported: () => void | Promise<void>;
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '导入失败';
}

function rowsOf(result: LinkInstallResult): LinkInstallItem[] {
  return result.items ?? [result as LinkInstallItem];
}

export function LinkImport({ onImported }: Props) {
  const uid = useId();
  const [link, setLink] = useState('');
  const [placement, setPlacement] = useState<'auto' | 'local' | 'opensandbox'>('auto');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<LinkInstallResult | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!link.trim()) {
      setError('请填写 HTTPS 链接');
      return;
    }
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const data = await importCapabilityLink({
        link: link.trim(),
        placement,
        enable: true,
        scope: 'global',
      });
      setResult(data);
      await onImported();
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusy(false);
    }
  }

  const rows = result ? rowsOf(result) : [];

  return (
    <section className="cap-link" aria-labelledby={`${uid}-title`}>
      <div className="cap-link-head">
        <h3 id={`${uid}-title`}>从链接一键安装</h3>
        <span className="cap-hint">
          支持 <code className="mono">skill+https://…zip</code>、
          <code className="mono">mcp+https://…json</code>，或按内容识别。
        </span>
      </div>
      <form className="cap-link-form" onSubmit={(event) => void submit(event)}>
        <div className="cap-field">
          <label htmlFor={`${uid}-link`}>链接</label>
          <input
            id={`${uid}-link`}
            value={link}
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="skill+https://example.com/code-review.zip"
            aria-describedby={error ? `${uid}-error` : `${uid}-hint`}
            aria-invalid={Boolean(error)}
            onChange={(event) => setLink(event.target.value)}
          />
        </div>
        <div className="cap-field">
          <label htmlFor={`${uid}-placement`}>stdio 执行位置</label>
          <select
            id={`${uid}-placement`}
            value={placement}
            onChange={(event) =>
              setPlacement(event.target.value as 'auto' | 'local' | 'opensandbox')
            }
          >
            <option value="auto">自动（本机未开启时用沙箱）</option>
            <option value="local">本机</option>
            <option value="opensandbox">沙箱</option>
          </select>
          <span className="cap-hint" id={`${uid}-hint`}>
            远程 MCP 没有执行位置；导入成功后默认全局开启。
          </span>
        </div>
        <button type="submit" className="primary-btn" disabled={busy}>
          {busy ? '导入中…' : '导入并开启'}
        </button>
      </form>

      {error && (
        <p className="error-text" id={`${uid}-error`} role="alert">
          {error}
        </p>
      )}

      {rows.length > 0 && (
        <ul className="cap-link-results" aria-label="导入结果">
          {rows.map((row) => (
            <li key={`${row.kind ?? result?.kind}-${row.name}`}>
              <span className="mono">{row.name}</span>
              {row.error ? (
                <span className="error-text">
                  {row.error}
                  {row.error_code ? `（${row.error_code}）` : ''}
                </span>
              ) : (
                <span className="cap-badge is-ok">
                  {row.active || row.enabled ? '已开启' : '已导入，未开启'}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
