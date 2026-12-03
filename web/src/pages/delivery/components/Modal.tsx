/** 交付控制台的原生 <dialog>：焦点、Esc、顶层与背景 inert 交给浏览器。
 *
 * jsdom / 老浏览器没有 showModal 时退回 open 属性，样式仍可按 [open] 显示。
 */
import { useEffect, useId, useRef, type ReactNode } from 'react';

interface Props {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** 固定在弹窗底部、不随正文滚动的操作区。 */
  footer?: ReactNode;
  wide?: boolean;
}

export function Modal({ open, title, onClose, children, footer, wide = false }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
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
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={`deliver-modal${wide ? ' is-wide' : ''}`}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClose={onClose}
    >
      {open && (
        <>
          <div className="deliver-modal-head">
            <h2 id={titleId}>{title}</h2>
            <button type="button" className="deliver-modal-close" aria-label="关闭" onClick={onClose}>
              ×
            </button>
          </div>
          <div className="deliver-modal-body">{children}</div>
          {footer && <div className="deliver-modal-foot">{footer}</div>}
        </>
      )}
    </dialog>
  );
}
