import { useState } from 'react';
import type { Priority } from '../types';
import { useDeliveryActions } from '../useDeliveryActions';
import { Modal } from './Modal';

interface Props {
  open: boolean;
  projectId: string;
  onClose: () => void;
}

export function TaskCreateModal({ open, projectId, onClose }: Props) {
  const actions = useDeliveryActions();
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [priority, setPriority] = useState<Priority>('P2');
  const [assignee, setAssignee] = useState('');

  function submit() {
    if (!title.trim()) return;
    actions.task.mutate({
      projectId,
      title: title.trim(),
      description: description.trim() || '（未填写描述）',
      priority,
      assignee: assignee.trim(),
    });
    setTitle('');
    setDescription('');
    setPriority('P2');
    setAssignee('');
    onClose();
  }

  return (
    <Modal open={open} title="手工建单" onClose={onClose}>
      <div className="deliver-form">
        <label>
          标题
          <input value={title} onChange={(event) => setTitle(event.target.value)} placeholder="一句话说清问题" />
        </label>
        <label>
          描述（Markdown）
          <textarea
            rows={4}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="复现步骤 / 期望 / 实际"
          />
        </label>
        <div className="deliver-form-row">
          <label>
            优先级
            <select value={priority} onChange={(event) => setPriority(event.target.value as Priority)}>
              <option value="P0">P0 立即处理</option>
              <option value="P1">P1 本迭代</option>
              <option value="P2">P2 计划内</option>
              <option value="P3">P3 有空再说</option>
            </select>
          </label>
          <label>
            负责人
            <input
              value={assignee}
              onChange={(event) => setAssignee(event.target.value)}
              placeholder="留空为未指派"
            />
          </label>
        </div>
        <div className="deliver-form-actions">
          <button type="button" className="d-btn" onClick={onClose}>
            取消
          </button>
          <button type="button" className="d-btn is-primary" disabled={!title.trim()} onClick={submit}>
            创建任务
          </button>
        </div>
      </div>
    </Modal>
  );
}
