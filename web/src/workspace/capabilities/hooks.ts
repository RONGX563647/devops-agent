import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from '../../components/Toast';
import { reasonOf } from './errors';

const REFRESH_KEYS = [
  'capabilities',
  'capabilities-effective',
  'capability-detail',
  'tool-schemas',
] as const;

/** 让三类查询一起失效；前缀匹配，带 session / profile 的 key 也会命中。 */
export function useRefreshCapabilities(): () => void {
  const client = useQueryClient();
  return () => {
    for (const key of REFRESH_KEYS) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** `run` 的入参就是 mutation 变量；无参操作把 `A` 留成 `void` 即可。 */
export function useCapabilityWrite<T, A = void>(
  run: (arg: A) => Promise<T>,
  success: (value: T) => string,
  after?: () => void,
) {
  const refresh = useRefreshCapabilities();
  return useMutation({
    mutationFn: run,
    onSuccess: (value) => {
      refresh();
      after?.();
      toast(success(value));
    },
    onError: (err) => {
      refresh();
      toast(reasonOf(err), 'error');
    },
  });
}
