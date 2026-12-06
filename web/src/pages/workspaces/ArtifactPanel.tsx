/** 回灌补丁面板：列出 artifacts 里的 patch，并提供「应用到工作区」。
 *
 * 「应用」会改用户的工作树，所以必须先确认：确认框用原生 `<dialog>`，
 * 焦点、Esc、顶层与背景 inert 交给浏览器。取消按钮带 autofocus —— 破坏性
 * 确认里默认焦点要落在安全的那一侧。
 *
 * 截断的补丁（`partial`）不能应用：内容缺一半，apply 必然失败。按钮直接禁用，
 * 并说明原因，而不是让用户点了再吃一个 409。
 */

import { useEffect, useRef, useState } from 'react';
import { toast } from '../../components/Toast';
import type { WorkspaceArtifact } from '../../types';
import { formatDateTime } from '../../workspace/time';

interface Props {
  items: WorkspaceArtifact[];
  loading: boolean;
  /** 把补丁应用到宿主工作树；后端先 `--check`，冲突会抛错。 */
  onApply: (name: string) => Promise<void>;
}

function bytesLabel(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${(value / 1024 / 1024).toFixed(1)} MiB`;
}

export function ArtifactPanel({ items, loading, onApply }: Props) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [pending, setPending] = useState<WorkspaceArtifact | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (pending && !dialog.open) {
      if (typeof dialog.showModal === 'function') {
        try {
          dialog.showModal();
        } catch {
          dialog.setAttribute('open', '');
        }
      } else {
        dialog.setAttribute('open', '');
      }
    }
  }, [pending]);

  function close() {
    const dialog = dialogRef.current;
    setPending(null);
    if (!dialog) return;
    if (typeof dialog.close === 'function') dialog.close();
    else dialog.removeAttribute('open');
  }

  /** 原生 close 事件（Esc / 浏览器关闭）只清状态，不再去调 close —— 否则自激。 */
  function handleClosed() {
    setPending(null);
  }

  async function apply() {
    if (!pending) return;
    const name = pending.name;
    close();
    setBusy(true);
    try {
      await onApply(name);
      toast('补丁已应用到工作区');
    } catch (exc) {
      toast(exc instanceof Error ? exc.message : '应用失败', 'error');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="wsp-card" aria-labelledby="wsp-artifacts-title">
      <div className="wsp-card-head">
        <h2 id="wsp-artifacts-title">回灌补丁</h2>
        <span className="wsp-card-tag">{items.length} 个</span>
      </div>
      <p className="wsp-field-hint">
        沙箱里的改动每次对话结束后取回，落成补丁文件。补丁默认不改动你的工作树，
        需要时在这里显式应用；应用前会先检查能否干净地打上。
      </p>

      {loading ? (
        <p className="wsp-field-hint">正在读取补丁…</p>
      ) : items.length === 0 ? (
        <p className="wsp-field-hint">
          还没有补丁：跑一轮对话后改动会自动取回到这里。
        </p>
      ) : (
        <ul className="wsp-artifacts">
          {items.map((item) => (
            <li key={item.name} className="wsp-artifact">
              <div className="wsp-artifact-main">
                <span className="wsp-artifact-name wsp-mono" title={item.name}>
                  {item.name}
                </span>
                <span className="wsp-artifact-meta">
                  {bytesLabel(item.bytes)} · {formatDateTime(item.modified_at)}
                </span>
              </div>
              {item.partial ? (
                <span className="wsp-card-tag is-warn" title="内容被截断，无法完整应用">
                  已截断
                </span>
              ) : (
                <button
                  type="button"
                  className="wsp-btn"
                  disabled={busy}
                  onClick={() => setPending(item)}
                >
                  应用
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      <dialog
        ref={dialogRef}
        className="wsp-dlg"
        aria-labelledby="wsp-apply-title"
        onClose={handleClosed}
      >
        {pending ? (
          <form method="dialog" className="wsp-dlg-form">
            <div className="wsp-dlg-head">
              <h2 id="wsp-apply-title">把这个补丁应用到工作区？</h2>
            </div>
            <div className="wsp-dlg-body">
              <p>
                <code>{pending.name}</code>（{bytesLabel(pending.bytes)}）会被写进宿主工作树。
                应用前会先检查能否干净地打上；打不上时不会改动任何文件。
              </p>
              <p>应用后改动会留在工作树的未提交状态，需要你自己决定是否提交。</p>
            </div>
            <div className="wsp-dlg-foot">
              <span className="wsp-dlg-foot-note">改动只落在这里，不会推送到远端。</span>
              <button type="submit" value="cancel" className="wsp-btn" autoFocus>
                取消
              </button>
              <button type="button" className="wsp-btn" onClick={() => void apply()}>
                应用
              </button>
            </div>
          </form>
        ) : null}
      </dialog>
    </section>
  );
}
