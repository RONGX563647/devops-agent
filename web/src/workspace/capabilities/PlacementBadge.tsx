/** 执行位置徽标：`remote` 表示 http/sse MCP，本身不落在任何执行面。 */
import type { CapabilityPlacement } from '../../types/capability';

const LABELS: Record<CapabilityPlacement, string> = {
  local: '本机',
  opensandbox: '沙箱',
  auto: '自动',
  remote: '远程',
};

export function PlacementBadge({ placement }: { placement: CapabilityPlacement }) {
  return (
    <span
      className={`cap-badge cap-placement-${placement}`}
      title={`执行位置：${LABELS[placement]}`}
    >
      {LABELS[placement]}
    </span>
  );
}
