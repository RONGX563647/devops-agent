import { useState } from 'react';
import { fetchProviderModels, fetchProviders, refreshProviderModels } from '../../../api/client';
import type { ProviderModel, ProvidersPayload } from '../../../types';

/** 一次模型列表取数的结果。`code` 为 `''` 表示还没取过。 */
export interface ModelsState {
  loading: boolean;
  code: string;
  total: number;
  stale: boolean;
}

const IDLE: ModelsState = { loading: false, code: '', total: 0, stale: false };

export interface CatalogState {
  providers: ProvidersPayload | null;
  error: string;
  models: ProviderModel[];
  state: ModelsState;
  loadProviders: () => Promise<void>;
  loadModels: (providerId: string, force: boolean) => Promise<void>;
  resetModels: () => void;
  reset: () => void;
}

export function useCatalog(): CatalogState {
  const [providers, setProviders] = useState<ProvidersPayload | null>(null);
  const [error, setError] = useState('');
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [state, setState] = useState<ModelsState>(IDLE);

  async function loadProviders(): Promise<void> {
    setError('');
    try {
      setProviders(await fetchProviders());
    } catch {
      setProviders(null);
      setError('读取网关清单失败：config/providers.yaml 可能有语法或取值错误');
    }
  }

  async function loadModels(providerId: string, force: boolean): Promise<void> {
    if (!providerId) return;
    setState((prev) => ({ ...prev, loading: true }));
    try {
      const body = force
        ? await refreshProviderModels(providerId)
        : await fetchProviderModels(providerId);
      setModels(body.items);
      setState({ loading: false, code: body.code, total: body.total, stale: body.stale });
    } catch {
      setModels([]);
      setState({ loading: false, code: 'unavailable', total: 0, stale: false });
    }
  }

  function resetModels(): void {
    setModels([]);
    setState(IDLE);
  }

  function reset(): void {
    setProviders(null);
    setError('');
    resetModels();
  }

  return { providers, error, models, state, loadProviders, loadModels, resetModels, reset };
}
