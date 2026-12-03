/** 测试 Agent：手动跑一轮；环境不可用整体失败且不建单，同一失败只追加复现记录。 */
import { useState } from 'react';
import { runTestAgent } from '../demoStore';
import type { Container } from '../types';
import { ContainerBadge } from './StatusBadge';
import { Modal } from './Modal';

interface Props {
  open: boolean;
  projectId: string;
  projectName: string;
  testContainers: Container[];
  onClose: () => void;
}

export function TestAgentModal({ open, projectId, projectName, testContainers, onClose }: Props) {
  const [result, setResult] = useState<number | null>(null);
  const blocked = testContainers.some(
    (item) => item.state === 'unhealthy' || item.state === 'exited',
  );

  function run() {
    setResult(runTestAgent(projectId));
  }

  return (
    <Modal open={open} title="测试 Agent · 跑一轮" onClose={onClose}>
      <p className="deliver-muted">
        手动触发；按用例执行 test 环境，失败项自动建单（created_by=agent:test），环境不可用时不建单。
      </p>
      <ul className="deliver-recent">
        {testContainers.map((item) => (
          <li key={item.id}>
            <span>{item.service}</span>
            <ContainerBadge state={item.state} />
            <span className="deliver-muted mono">{item.healthNote}</span>
          </li>
        ))}
        {testContainers.length === 0 && <li className="deliver-muted">test 环境没有运行中的容器。</li>}
      </ul>
      {blocked && (
        <p className="deliver-warn" role="note">
          当前 test 环境有异常容器：本轮会整体失败并给出原因，不会生成假单。
        </p>
      )}
      {result !== null && (
        <p className="deliver-ok" role="status">
          {result > 0
            ? `本轮生成 ${result} 张待办单，已附用例、响应码、日志片段与 commit。`
            : '本轮没有新增单：环境不可用，或同类失败已存在（已追加复现记录）。'}
        </p>
      )}
      <div className="deliver-form-actions">
        <button type="button" className="d-btn" onClick={onClose}>
          关闭
        </button>
        <button type="button" className="d-btn is-primary" onClick={run}>
          开始跑 {projectName} 的用例
        </button>
      </div>
    </Modal>
  );
}
