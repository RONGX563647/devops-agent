import type { ProviderModel } from '../../../types';
import { discoveryText, modelOptionLabel } from './capability';

interface Props {
  value: string;
  providerId: string;
  models: ProviderModel[];
  loading: boolean;
  code: string;
  total: number;
  stale: boolean;
  disabled?: boolean;
  onChange: (model: string) => void;
  onLoad: () => void;
  onRefresh: () => void;
}

export function ModelCombobox({
  value,
  providerId,
  models,
  loading,
  code,
  total,
  stale,
  disabled,
  onChange,
  onLoad,
  onRefresh,
}: Props) {
  const listId = `mc-models-${providerId || 'default'}`;
  return (
    <>
      <div className="mc-pick">
        <input
          className="mc-input mono"
          aria-label="模型名"
          list={listId}
          value={value}
          disabled={disabled}
          placeholder="可手填，例如 qwen3.8-max"
          onFocus={onLoad}
          onChange={(event) => onChange(event.target.value)}
          onBlur={(event) => onChange(event.target.value.trim())}
        />
        <button
          type="button"
          className="ghost-btn mc-pick-refresh"
          disabled={disabled || loading}
          title="绕过缓存，重新向网关要一次模型列表"
          onClick={onRefresh}
        >
          {loading ? '取…' : '刷新'}
        </button>
      </div>
      <datalist id={listId}>
        {models.map((item) => (
          <option key={item.id} value={item.id}>
            {modelOptionLabel(item)}
          </option>
        ))}
      </datalist>
      <span className="mcd-row-hint">
        {code === '' ? '聚焦这里会取一次模型列表；也可以直接手填' : discoveryText(code, total, stale)}
      </span>
    </>
  );
}
