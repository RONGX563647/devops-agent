/** 能力写操作的共用外壳：统一的缓存失效、成功/失败提示。
 *
 * 卡片与「添加」面板都改同一批缓存：清单、本会话生效面、工具 schema
 * （MCP 就绪后工具会多出来，不刷新表格就会少一行）。
 */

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
      // 失败也刷新：health / last_error 已经落库，界面要跟上
      refresh();
      toast(reasonOf(err), 'error');
    },
  });
}
