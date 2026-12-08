import { useQuery } from '@tanstack/react-query';
import {
  fetchWorkflowDeploys,
  fetchWorkflowProjects,
  fetchWorkflowRuns,
  fetchWorkflowServices,
  fetchWorkflowTasks,
} from '../../api/workflow';
import type { WorkflowProject, WorkflowService } from '../../types';
import { buildDeliveryState, type DeliverySource } from './adapters';
import { teamRoles } from './roles';
import type { DeliveryState } from './types';

export interface DeliveryQuery {
  data: DeliveryState;
  isLoading: boolean;
  error: string;
  reload: () => void;
}

async function collect(project: WorkflowProject): Promise<WorkflowService[]> {
  try {
    return await fetchWorkflowServices(project.id);
  } catch {
    return [];
  }
}

async function loadSource(): Promise<DeliverySource> {
  const [projects, tasks, deploys, runs] = await Promise.all([
    fetchWorkflowProjects(),
    fetchWorkflowTasks(),
    fetchWorkflowDeploys(),
    fetchWorkflowRuns(),
  ]);
  const services = (await Promise.all(projects.map(collect))).flat();
  return { projects, services, tasks, deploys, runs };
}

export function useDeliveryData(): DeliveryQuery {
  const query = useQuery({
    queryKey: ['delivery'],
    queryFn: loadSource,
    refetchOnWindowFocus: true,
  });
  const data = query.data
    ? buildDeliveryState(query.data, teamRoles)
    : { ...emptyState(), roles: teamRoles };
  return {
    data,
    isLoading: query.isLoading,
    error: query.error instanceof Error ? query.error.message : query.error ? '加载失败' : '',
    reload: () => {
      void query.refetch();
    },
  };
}

function emptyState(): DeliveryState {
  return { projects: [], deployments: [], containers: [], tasks: [], roles: [] };
}
