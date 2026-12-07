import { useEffect, useState } from 'react';
import type { ModelPatch } from '../../types';

const TOUR_KEY = 'cfg.tour.v1';

const STEPS = [
  {
    title: '换模型在输入栏',
    body: '对话下方的「模型」chip 里可以跨网关挑；这里（设置）只管参数。',
  },
  {
    title: '来源徽标说明这个值是谁定的',
    body: '「代码默认 / yaml 基线 / 配置库 / 环境变量」四层，点徽标看完整链路。',
  },
  {
    title: '保存范围二选一',
    body: '「本次会话」换会话即失效；「全局默认」写进 config/model.local.yaml。',
  },
] as const;

function readFlag(): boolean {
  try {
    return localStorage.getItem(TOUR_KEY) === 'done';
  } catch {
    return true;
  }
}

function writeFlag(): void {
  try {
    localStorage.setItem(TOUR_KEY, 'done');
  } catch {
  }
}

export function Tour() {
  const [step, setStep] = useState(() => (readFlag() ? -1 : 0));

  useEffect(() => {
    if (step < 0) return undefined;
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setStep(-1);
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [step]);

  if (step < 0 || step >= STEPS.length) return null;
  const current = STEPS[step];

  function finish() {
    writeFlag();
    setStep(-1);
  }

  return (
    <aside className="tour" aria-label="首次使用引导">
      <div className="tour-body">
        <p className="tour-step">
          第 {step + 1} / {STEPS.length} 步
        </p>
        <h3 className="tour-title">{current.title}</h3>
        <p className="tour-text">{current.body}</p>
      </div>
      <div className="tour-actions">
        <button type="button" className="ghost-btn" onClick={finish}>
          不再提示
        </button>
        {step > 0 && (
          <button type="button" className="ghost-btn" onClick={() => setStep(step - 1)}>
            上一步
          </button>
        )}
        <button
          type="button"
          className="primary-btn"
          onClick={() => (step + 1 >= STEPS.length ? finish() : setStep(step + 1))}
        >
          {step + 1 >= STEPS.length ? '知道了' : '下一步'}
        </button>
      </div>
    </aside>
  );
}

export interface Preset {
  id: string;
  label: string;
  summary: string;
  patch: ModelPatch;
}

/** 预设不动 `provider` / `model`：模型是用户显式选的，不该被「省钱」顺手改掉。 */
export const PRESETS: Preset[] = [
  {
    id: 'save',
    label: '省钱',
    summary: '少试几次、不重试、更早压缩',
    patch: { max_iters: 4, model_max_retries: 0, agent_max_retries: 0, context_buffer_ratio: 0.1 },
  },
  {
    id: 'long',
    label: '长文',
    summary: '尽量塞满窗口再压缩',
    patch: { context_auto: true, trigger_ratio: 0.85 },
  },
  {
    id: 'strict',
    label: '严格',
    summary: '输出更确定、工具串行',
    patch: { temperature: 0, parallel_tool_calls: false },
  },
];
