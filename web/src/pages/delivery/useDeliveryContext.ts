/** 项目 / 环境上下文：放在 URL 上，部署、容器、任务页共享同一选择。 */
import { useSearchParams } from 'react-router-dom';
import { useDeliveryData } from './demoStore';
import type { DeliveryState, EnvName, Project } from './types';

export interface DeliveryContextValue {
  data: DeliveryState;
  project: Project | undefined;
  projectId: string;
  env: EnvName;
  setContext: (next: { projectId?: string; env?: EnvName }) => void;
}

export function useDeliveryContext(): DeliveryContextValue {
  const data = useDeliveryData();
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

  return { data, project, projectId: project?.id ?? '', env, setContext };
}
