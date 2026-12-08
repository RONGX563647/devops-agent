import { useState } from 'react';
import type { Priority } from '../types';
import { useDeliveryActions } from '../useDeliveryActions';
import { Modal } from './Modal';

interface DraftRow {
  key: string;
  title: string;
  description: string;
  priority: Priority;
  checked: boolean;
}

const PARSED: Omit<DraftRow, 'key' | 'checked'>[] = [
  {
    title: '登录页在 Safari 下白屏',
    description: '验收标准：Safari 17 / iOS 17 打开登录页可正常渲染；附复现步骤与截图。',
    priority: 'P1',
  },
  {
    title: '订单导出补充时区字段',
    description: '验收标准：导出的 created_at 带 +08:00 时区；覆盖单页与大数据量两种场景。',
    priority: 'P2',
  },
  {
    title: '支付回调支持指数退避重试',
    description: '验收标准：失败后按 1s / 4s / 9s 重试三次，最终失败进入死信队列并告警。',
    priority: 'P1',
  },
];

interface Props {
  open: boolean;
  projectId: string;
  onClose: () => void;
}

export function ProductDocModal({ open, projectId, onClose }: Props) {
  const actions = useDeliveryActions();
  const [link, setLink] = useState('');
  const [rows, setRows] = useState<DraftRow[]>([]);

  function parse() {
    setRows(
      PARSED.map((item, index) => ({
        ...item,
        key: `draft-${index}`,
        checked: true,
      })),
    );
  }

  function patch(key: string, next: Partial<DraftRow>) {
    setRows((prev) => prev.map((item) => (item.key === key ? { ...item, ...next } : item)));
  }

  function confirm() {
    const picked = rows.filter((item) => item.checked);
    actions.drafts.mutate({
      projectId,
      drafts: picked.map((item) => ({
        title: item.title,
        description: item.description,
        priority: item.priority,
      })),
      sourceRef: link || 'feishu-doc:manual',
    });
    setRows([]);
    setLink('');
    onClose();
  }

  return (
    <Modal open={open} title="产品 Agent · 飞书文档拆单" onClose={onClose} wide>
      <p className="deliver-muted">
        粘贴飞书需求 / 会议纪要链接；平台解析后生成草稿列表，不直接入库。逐条勾选、改标题、调优先级，
        确认后才批量建单（created_by=agent:pm，保留原文溯源）。
      </p>
      <div className="deliver-form">
        <label>
          飞书文档链接
          <input
            value={link}
            onChange={(event) => setLink(event.target.value)}
            placeholder="https://feishu.cn/docx/..."
          />
        </label>
        <button type="button" className="d-btn" disabled={!link.trim()} onClick={parse}>
          解析文档并生成草稿
        </button>
      </div>

      {rows.length > 0 && (
        <>
          <h4 className="deliver-section-title">草稿列表 · 勾选后才会建单</h4>
          <ul className="deliver-drafts">
            {rows.map((item) => (
              <li key={item.key}>
                <label className="deliver-check">
                  <input
                    type="checkbox"
                    checked={item.checked}
                    onChange={(event) => patch(item.key, { checked: event.target.checked })}
                  />
                  <input
                    className="deliver-draft-title"
                    value={item.title}
                    onChange={(event) => patch(item.key, { title: event.target.value })}
                    aria-label="草稿标题"
                  />
                  <select
                    value={item.priority}
                    onChange={(event) => patch(item.key, { priority: event.target.value as Priority })}
                    aria-label="草稿优先级"
                  >
                    <option value="P0">P0</option>
                    <option value="P1">P1</option>
                    <option value="P2">P2</option>
                    <option value="P3">P3</option>
                  </select>
                </label>
                <p className="deliver-muted">{item.description}</p>
              </li>
            ))}
          </ul>
          <div className="deliver-form-actions">
            <button type="button" className="d-btn" onClick={onClose}>
              取消
            </button>
            <button
              type="button"
              className="d-btn is-primary"
              disabled={!rows.some((item) => item.checked)}
              onClick={confirm}
            >
              确认建单 {rows.filter((item) => item.checked).length} 张
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}
