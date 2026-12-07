import type { ModelSource } from '../../../types';
import { sourceHint, sourceLabel } from './capability';

export function SourceBadge({ source, pending }: { source: ModelSource; pending?: boolean }) {
  return (
    <span
      className={`mc-src is-${pending ? 'pending' : source}`}
      title={pending ? '草稿改动，保存后才生效' : sourceHint(source)}
    >
      {pending ? '待保存' : sourceLabel(source)}
    </span>
  );
}
