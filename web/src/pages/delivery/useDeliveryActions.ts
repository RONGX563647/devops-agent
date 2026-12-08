import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from '../../components/Toast';
import type { TaskStatus as PathTaskStatus } from './types';
import {
  decideApproval,
  createDeployment,
  createDraftTasks,
  createProject,
  createTask,
  failDeployment,
  moveTask,
  probeDeployment,
  rollbackDeployment,
  startDeployment,
} from './mutations';

function useDeliveryMutation<TArgs, TResult>(
  run: (args: TArgs) => Promise<TResult>,
  success: (result: TResult) => string,
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (result) => {
      toast(success(result));
      void client.invalidateQueries({ queryKey: ['delivery'] });
    },
    onError: (error) => {
      toast(error instanceof Error ? error.message : '操作失败', 'error');
    },
  });
}

export function useDeliveryActions() {
  return {
    project: useDeliveryMutation(createProject, (id) => `已接入项目 ${id}`),
    task: useDeliveryMutation(createTask, () => '任务已创建'),
    drafts: useDeliveryMutation(
      (args: {
        projectId: string;
        drafts: { title: string; description: string; priority: 'P0' | 'P1' | 'P2' | 'P3' }[];
        sourceRef: string;
      }) => createDraftTasks(args.projectId, args.drafts, args.sourceRef),
      () => '草稿已批量建单',
    ),
    moveTask: useDeliveryMutation(
      (args: { id: string; status: PathTaskStatus }) => moveTask(args.id, args.status),
      () => '任务状态已更新',
    ),
    deploy: useDeliveryMutation(createDeployment, (id) => `部署单 ${id} 已创建`),
    startDeploy: useDeliveryMutation(startDeployment, () => '部署已开始'),
    failDeploy: useDeliveryMutation(
      (args: { id: string; reason: string }) => failDeployment(args.id, args.reason),
      () => '部署已标记失败',
    ),
    rollback: useDeliveryMutation(rollbackDeployment, () => '回滚单已创建'),
    approve: useDeliveryMutation(
      (args: { id: string; approved: boolean; decidedBy: string }) =>
        decideApproval(args.id, args.approved, args.decidedBy),
      (state) => (state === 'approved' ? '已批准，部署可以开始' : '已拒绝'),
    ),
    probe: useDeliveryMutation(
      (args: { id: string; baseUrl: string }) => probeDeployment(args.id, args.baseUrl),
      (suggestion) => suggestion || '探活通过',
    ),
  };
}
