import { useState } from 'react';
import type { EnvName, Project, Task, TriggerKind } from '../types';
import { useDeliveryActions } from '../useDeliveryActions';
import { Modal } from './Modal';

interface Props {
  open: boolean;
  project: Project | undefined;
  env: EnvName;
  tasks: Task[];
  onClose: () => void;
  onCreated: (deploymentId: string) => void;
}

export function DeployCreateModal({ open, project, env, tasks, onClose, onCreated }: Props) {
  const actions = useDeliveryActions();
  const [trigger, setTrigger] = useState<TriggerKind>(env === 'prod' ? 'tag' : 'manual');
  const [version, setVersion] = useState('');
  const [commit, setCommit] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const valid = Boolean(project) && version.trim().length > 0 && commit.trim().length > 0;

  function toggleTask(id: string) {
    setPicked((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));
  }

  function submit() {
    if (!project || !valid) return;
    actions.deploy.mutate(
      {
        projectId: project.id,
        env,
        commit: commit.trim(),
        image: `${project.name}:${commit.trim()}`,
      },
      { onSuccess: (deployId) => onCreated(deployId) },
    );
    setVersion('');
    setCommit('');
    setPicked([]);
    onClose();
  }

  return (
    <Modal open={open} title={`发起部署 · ${env}`} onClose={onClose}>
      <div className="deliver-form">
        <div className="deliver-form-row">
          <label>
            触发方式
            <select value={trigger} onChange={(event) => setTrigger(event.target.value as TriggerKind)}>
              <option value="manual">手动选 commit</option>
              <option value="tag">tag（v*）</option>
              {env === 'test' && <option value="main">main 分支</option>}
              {env === 'test' && <option value="feature">feature 分支（只构建）</option>}
            </select>
          </label>
          <label>
            {trigger === 'tag' ? 'Tag' : '版本标识'}
            <input
              value={version}
              onChange={(event) => setVersion(event.target.value)}
              placeholder={trigger === 'tag' ? 'v0.9.4' : '可读版本 / 短 sha'}
            />
          </label>
        </div>
        <label>
          Commit
          <input
            value={commit}
            onChange={(event) => setCommit(event.target.value)}
            placeholder="例如 a1b2c3d"
          />
        </label>
        {env === 'prod' && (
          <p className="deliver-warn" role="note">
            生产部署会创建「待确认」单，15 分钟内未确认自动过期；确认后才开始构建与停旧起新。
          </p>
        )}
        <fieldset className="deliver-tasks">
          <legend>关联任务（可选，部署成功后自动推进状态）</legend>
          {tasks.length === 0 && <p className="deliver-muted">当前项目没有未关闭的任务。</p>}
          {tasks.map((task) => (
            <label key={task.id} className="deliver-check">
              <input
                type="checkbox"
                checked={picked.includes(task.id)}
                onChange={() => toggleTask(task.id)}
              />
              <span>{task.title}</span>
              <span className="mono deliver-muted">{task.id}</span>
            </label>
          ))}
        </fieldset>
        <div className="deliver-form-actions">
          <button type="button" className="d-btn" onClick={onClose}>
            取消
          </button>
          <button type="button" className="d-btn is-primary" disabled={!valid} onClick={submit}>
            {env === 'prod' ? '创建待确认部署单' : '创建并开始部署'}
          </button>
        </div>
      </div>
    </Modal>
  );
}
