/** 执行环境条：常驻 badge + 降级横幅 + 失败阻断卡片 + 诊断面板。
 *
 * 三层递进：状态条说明「在哪跑」，降级横幅说明「为什么降级」，阻断卡片说明
 * 「为什么不能发」。local 永远带「无隔离」，避免用户把它当成沙箱。
 */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchSandboxStatus, retrySandbox, runSandboxCheck } from '../api/sandbox';
import type { CheckStatus, SandboxCheck, SandboxStatus } from '../types';

const MODE_LABEL: Record<string, string> = {
  local: '本机执行',
  docker: 'Docker',
  opensandbox: 'OpenSandbox',
  mixed: '混合环境',
};

const ISOLATION_LABEL: Record<string, string> = {
  none: '无隔离',
  container: '容器隔离',
  remote: '远端隔离',
};

const STAGE_LABEL: Record<string, string> = {
  probing: '探测运行时',
  initializing: '初始化执行环境',
  ready: '就绪',
  failed: '初始化失败',
  unknown: '等待初始化',
};

const CHECK_ICON: Record<CheckStatus, string> = {
  pass: '✓',
  fail: '✗',
  skip: '–',
};

function toneOf(status: SandboxStatus): string {
  if (status.state === 'failed') return 'is-bad';
  if (status.state === 'degraded') return 'is-warn';
  return 'is-ok';
}

function StatusBar({ data, tone, isolation }: { data: SandboxStatus; tone: string; isolation: string }) {
  return (
    <div className="exec-bar">
      <span className={`exec-badge ${tone}`} role="status" aria-live="polite">
        <span className="exec-dot" aria-hidden="true" />
        {MODE_LABEL[data.effective] ?? data.effective} · {isolation}
      </span>
      {data.state === 'degraded' || data.state === 'failed' ? (
        <span className="exec-code mono">{data.code || 'degraded'}</span>
      ) : null}
    </div>
  );
}

function CheckingBanner({ data, onDiagnose }: { data: SandboxStatus; onDiagnose: () => void }) {
  return (
    <div className="exec-banner is-info" role="status">
      <span className="exec-banner-title">正在准备执行环境</span>
      <span className="exec-banner-body">
        {STAGE_LABEL[data.progress.stage] ?? data.progress.stage} · 已用{' '}
        {Math.round(data.progress.elapsed_ms / 1000)}s
      </span>
      <span className="exec-actions">
        <button type="button" className="exec-btn" onClick={onDiagnose}>
          查看诊断
        </button>
      </span>
    </div>
  );
}

function FailedBanner({
  data,
  onRetry,
  onDiagnose,
}: {
  data: SandboxStatus;
  onRetry: () => void;
  onDiagnose: () => void;
}) {
  return (
    <div className="exec-blocked" role="alert">
      <span className="exec-banner-title">执行环境不可用，已阻止发送</span>
      <span className="exec-banner-body">
        {data.message || data.hint || '初始化失败'}
        {data.code ? <span className="exec-code mono"> {data.code}</span> : null}
      </span>
      {data.hint ? <span className="exec-hint">{data.hint}</span> : null}
      <span className="exec-actions">
        {data.retryable ? (
          <button type="button" className="exec-btn is-primary" onClick={onRetry}>
            重试
          </button>
        ) : null}
        <button type="button" className="exec-btn" onClick={onDiagnose}>
          查看诊断
        </button>
        <Link className="exec-btn" to="/?tab=settings&domain=sandbox">
          打开设置
        </Link>
      </span>
    </div>
  );
}

function DegradedBanner({
  data,
  onRetry,
  onDiagnose,
  onDismiss,
}: {
  data: SandboxStatus;
  onRetry: () => void;
  onDiagnose: () => void;
  onDismiss: () => void;
}) {
  return (
    <div className="exec-banner is-warn" role="status">
      <span className="exec-banner-title">已回退到本机执行（无隔离）</span>
      <span className="exec-banner-body">
        {data.message || data.hint || data.reason || '远端执行环境不可用'}
        {data.code ? <span className="exec-code mono"> {data.code}</span> : null}
      </span>
      {data.hint ? <span className="exec-hint">{data.hint}</span> : null}
      <span className="exec-actions">
        <button type="button" className="exec-btn" onClick={onDiagnose}>
          查看诊断
        </button>
        {data.retryable ? (
          <button type="button" className="exec-btn" onClick={onRetry}>
            重试连接
          </button>
        ) : null}
        <button type="button" className="exec-btn is-ghost" onClick={onDismiss}>
          本次继续
        </button>
      </span>
    </div>
  );
}

function DoctorPanel({
  diagnosing,
  checkError,
  checks,
  onClose,
}: {
  diagnosing: boolean;
  checkError: string;
  checks: SandboxCheck[];
  onClose: () => void;
}) {
  return (
    <div className="exec-doctor" role="region" aria-label="执行环境诊断">
      <div className="exec-doctor-head">
        <span>诊断结果</span>
        <button type="button" className="exec-btn is-ghost" onClick={onClose}>
          收起
        </button>
      </div>
      {diagnosing ? <span className="exec-banner-body">检查中…</span> : null}
      {checkError ? <span className="exec-banner-body">{checkError}</span> : null}
      <ul className="exec-check-list">
        {checks.map((item) => (
          <li key={item.id} className={`exec-check is-${item.status}`}>
            <span className="exec-check-icon" aria-hidden="true">
              {CHECK_ICON[item.status]}
            </span>
            <span className="exec-check-label">{item.label}</span>
            <span className={`exec-check-status is-${item.status}`}>
              {item.status === 'pass' ? '通过' : item.status === 'fail' ? '失败' : '跳过'}
            </span>
            {item.detail ? <span className="exec-check-detail">{item.detail}</span> : null}
            {item.fix ? <CopyCommand command={item.fix} /> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ExecutionStatus() {
  const queryClient = useQueryClient();
  const [dismissed, setDismissed] = useState(false);
  const [doctorOpen, setDoctorOpen] = useState(false);
  const [diagnosing, setDiagnosing] = useState(false);
  const [checks, setChecks] = useState<SandboxCheck[]>([]);
  const [checkError, setCheckError] = useState('');

  const status = useQuery({
    queryKey: ['sandbox-status'],
    // 失败不抛到界面：状态条拿不到就静默，不打扰对话
    queryFn: async () => {
      try {
        return await fetchSandboxStatus();
      } catch {
        return null;
      }
    },
    retry: 0,
    staleTime: 4000,
    refetchOnWindowFocus: true,
    // 只在需要关注的状态下轮询；正常时减少无意义请求
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === 'degraded' || state === 'failed' || state === 'checking' ? 5000 : false;
    },
  });

  const data = status.data ?? null;
  if (!data) return null;

  const tone = toneOf(data);
  const isolation = ISOLATION_LABEL[data.isolation] ?? data.isolation;

  async function retry() {
    setDismissed(false);
    try {
      await retrySandbox();
    } finally {
      await queryClient.invalidateQueries({ queryKey: ['sandbox-status'] });
    }
  }

  async function diagnose() {
    setDoctorOpen(true);
    setDiagnosing(true);
    setCheckError('');
    try {
      const report = await runSandboxCheck();
      setChecks(report.checks);
    } catch (error) {
      setCheckError(error instanceof Error ? error.message : '诊断失败');
    } finally {
      setDiagnosing(false);
    }
  }

  return (
    <div className="exec-wrap">
      <StatusBar data={data} tone={tone} isolation={isolation} />
      {data.state === 'checking' ? (
        <CheckingBanner data={data} onDiagnose={() => void diagnose()} />
      ) : null}
      {data.state === 'failed' ? (
        <FailedBanner
          data={data}
          onRetry={() => void retry()}
          onDiagnose={() => void diagnose()}
        />
      ) : null}
      {data.state === 'degraded' && !dismissed ? (
        <DegradedBanner
          data={data}
          onRetry={() => void retry()}
          onDiagnose={() => void diagnose()}
          onDismiss={() => setDismissed(true)}
        />
      ) : null}
      {doctorOpen ? (
        <DoctorPanel
          diagnosing={diagnosing}
          checkError={checkError}
          checks={checks}
          onClose={() => setDoctorOpen(false)}
        />
      ) : null}
    </div>
  );
}

/** 复制修复命令：按钮 + 独立 role=status 气泡（气泡不放进按钮内，否则不播报）。 */
function CopyCommand({ command }: { command: string }) {
  const [message, setMessage] = useState('');

  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setMessage('已复制');
    } catch {
      setMessage('复制失败');
    }
    window.setTimeout(() => setMessage(''), 2000);
  }

  return (
    <span className="exec-copy">
      <code className="exec-copy-code">{command}</code>
      <button
        type="button"
        className="exec-copy-btn"
        aria-label={`复制命令：${command}`}
        onClick={() => void copy()}
      >
        复制
      </button>
      <span className="exec-copy-tip" role="status">
        {message}
      </span>
    </span>
  );
}

export default ExecutionStatus;
