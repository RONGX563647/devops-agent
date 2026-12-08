import { useSearchParams } from 'react-router-dom';
import { useDeliveryData } from './useDeliveryData';
import type { DeliveryState, EnvName, Project } from './types';

export interface DeliveryContextValue {
  data: DeliveryState;
  project: Project | undefined;
  projectId: string;
  env: EnvName;
  isLoading: boolean;
  error: string;
  reload: () => void;
  setContext: (next: { projectId?: string; env?: EnvName }) => void;
}

export function useDeliveryContext(): DeliveryContextValue {
  const query = useDeliveryData();
  const data = query.data;
  const [params, setParams] = useSearchParams();
  const projectId = params.get('project') ?? data.projects[0]?.id ?? '';
  const project = data.projects.find((item) => item.id === projectId) ?? data.projects[0];
  const env: EnvName = params.get('env') === 'prod' ? 'prod' : 'test';

  function setContext(next: { projectId?: string; env?: EnvName }) {
    const search = new URLSearchParams(params);
    if (next.projectId) search.set('project', next.projectId);
    if (next.env) search.set('env', next.env);
    setParams(search, { replace: true });
  }

  return {
    data,
    project,
    projectId: project?.id ?? '',
    env,
    isLoading: query.isLoading,
    error: query.error,
    reload: query.reload,
    setContext,
  };
}
