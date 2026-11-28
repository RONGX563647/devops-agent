/** 健康状态：先看「用户是否开启」，再看探测结果，两者不能混成一个字段。 */
import type { CapabilityHealth } from '../../types/capability';

const HEALTH_LABELS: Record<CapabilityHealth, string> = {
  unknown: '未探测',
  ready: '就绪',
  unhealthy: '异常',
  failed: '失败',
};

interface Props {
  enabled: boolean;
  health: CapabilityHealth;
  /** 探测失败的首行原因；只有存在时才附在状态后面。 */
  error?: string;
}

export function ProbeStatus({ enabled, health, error = '' }: Props) {
  const state = enabled ? health : 'disabled';
  const label = enabled ? HEALTH_LABELS[health] : '未启用';
  return (
    <span className={`cap-status is-${state}`} title={error || `状态：${label}`}>
      <span className="cap-dot" aria-hidden="true" />
      <span>{label}</span>
      {enabled && error ? <span className="cap-status-reason">{error}</span> : null}
    </span>
  );
}
