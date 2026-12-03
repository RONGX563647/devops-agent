/** 接入项目：填 Git 与默认分支，平台读取 Dockerfile / compose 并生成 test / prod 两环境。 */
import { useState } from 'react';
import { createProject } from '../demoStore';
import { Modal } from './Modal';

interface Props {
  open: boolean;
  onClose: () => void;
  onCreated: (projectId: string) => void;
}

export function ProjectCreateModal({ open, onClose, onCreated }: Props) {
  const [name, setName] = useState('');
  const [repo, setRepo] = useState('');
  const [branch, setBranch] = useState('main');
  const [owner, setOwner] = useState('');
  const [testDomain, setTestDomain] = useState('');
  const [prodDomain, setProdDomain] = useState('');
  const [detected, setDetected] = useState(false);

  const valid = name.trim().length > 0 && repo.trim().length > 0;

  function submit() {
    if (!valid) return;
    const project = createProject({
      name: name.trim(),
      repo: repo.trim(),
      branch: branch.trim() || 'main',
      owner: owner.trim() || '未指派',
      testDomain: testDomain.trim() || `${name.trim()}-test.internal`,
      prodDomain: prodDomain.trim() || `${name.trim()}.internal`,
    });
    onCreated(project.id);
    setName('');
    setRepo('');
    setOwner('');
    setTestDomain('');
    setProdDomain('');
    setDetected(false);
    onClose();
  }

  return (
    <Modal open={open} title="接入项目" onClose={onClose}>
      <div className="deliver-form">
        <label>
          项目名称
          <input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如 order-service" />
        </label>
        <label>
          Git 地址
          <input
            value={repo}
            onChange={(event) => setRepo(event.target.value)}
            placeholder="https://github.com/org/repo.git"
          />
        </label>
        <div className="deliver-form-row">
          <label>
            默认分支
            <input value={branch} onChange={(event) => setBranch(event.target.value)} />
          </label>
          <label>
            负责人
            <input value={owner} onChange={(event) => setOwner(event.target.value)} placeholder="未指派" />
          </label>
        </div>
        <div className="deliver-form-row">
          <label>
            test 域名
            <input
              value={testDomain}
              onChange={(event) => setTestDomain(event.target.value)}
              placeholder="留空自动生成"
            />
          </label>
          <label>
            prod 域名
            <input
              value={prodDomain}
              onChange={(event) => setProdDomain(event.target.value)}
              placeholder="留空自动生成"
            />
          </label>
        </div>
        <button type="button" className="d-btn" onClick={() => setDetected(true)}>
          检测服务清单
        </button>
        {detected && (
          <div className="deliver-detect">
            <p>
              已读取仓库：<strong>Dockerfile</strong> 与 <strong>docker-compose.yml</strong> 均存在。
            </p>
            <ul>
              <li>service app · 端口 8000 · 健康检查 /health</li>
              <li>生成环境 test / prod，部署前可分别覆盖域名与变量</li>
            </ul>
          </div>
        )}
        <div className="deliver-form-actions">
          <button type="button" className="d-btn" onClick={onClose}>
            取消
          </button>
          <button type="button" className="d-btn is-primary" disabled={!valid} onClick={submit}>
            接入并生成两环境
          </button>
        </div>
      </div>
    </Modal>
  );
}
