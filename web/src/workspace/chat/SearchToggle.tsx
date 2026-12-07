import { useQuery } from '@tanstack/react-query';
import { fetchSearchToolStatus } from '../../api/client';
import { GlobeIcon } from './icons';

interface Props {
  on: boolean;
  running: boolean;
  onToggle: () => void;
}

export function SearchToggle({ on, running, onToggle }: Props) {
  const query = useQuery({
    queryKey: ['tools-search'],
    queryFn: fetchSearchToolStatus,
    staleTime: Infinity,
    retry: 1,
  });
  const ready = query.data?.configured ?? false;
  const title = ready
    ? '联网检索：允许本轮调用 web_search，由模型判断是否需要检索'
    : `联网不可用：${query.data?.reason ?? '正在探测检索后端'}`;

  return (
    <button
      type="button"
      className={`search-toggle${on ? ' is-on' : ''}`}
      aria-pressed={on}
      aria-label="联网搜索"
      title={title}
      onClick={onToggle}
      disabled={running || !ready}
    >
      <GlobeIcon />
      <span>联网</span>
    </button>
  );
}
