import type { ReactNode } from 'react';
import type { ModelBound, ModelLayer, ModelPatch, ModelSource } from '../../../types';
import type { FieldSpec } from './groups';
import { NumInput } from './NumInput';
import { SourceBadge } from './Row';
import { EFFORTS } from './validation';

interface FieldRowProps {
  spec: FieldSpec;
  value: unknown;
  bound?: ModelBound;
  source?: ModelSource;
  dirty: boolean;
  layers: ModelLayer[] | null;
  chainOpen: boolean;
  highlight?: boolean;
  control?: ReactNode;
  onToggleChain: () => void;
  onPatch: (patch: ModelPatch) => void;
  onReset: () => void;
  onFocusField: () => void;
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? '开' : '关';
  if (typeof value === 'number') return value.toLocaleString('en-US');
  return String(value);
}

interface ControlProps extends Pick<FieldRowProps, 'spec' | 'value' | 'onPatch'> {
  bound?: ModelBound;
}

function TextControl({ spec, value, onPatch }: ControlProps) {
  return (
    <input
      className="mc-input mono"
      aria-label={spec.label}
      value={typeof value === 'string' ? value : ''}
      placeholder="未配置（走环境变量）"
      onChange={(event) => onPatch({ [spec.key]: event.target.value } as ModelPatch)}
      onBlur={(event) => {
        const text = event.target.value.trim();
        if (text !== (value ?? '')) onPatch({ [spec.key]: text === '' ? null : text } as ModelPatch);
      }}
    />
  );
}

function AutoControl({ spec, value, onPatch }: ControlProps) {
  return (
    <select
      className="mc-input"
      aria-label={spec.label}
      value={value === false ? 'false' : 'true'}
      onChange={(event) => onPatch({ [spec.key]: event.target.value === 'true' } as ModelPatch)}
    >
      <option value="true">跟随模型能力</option>
      <option value="false">用手填值</option>
    </select>
  );
}

function ChoiceOptions({ kind }: { kind: string }) {
  if (kind === 'tristate') {
    return (
      <>
        <option value="true">开</option>
        <option value="false">关</option>
      </>
    );
  }
  return EFFORTS.map((item) => (
    <option key={item} value={item}>
      {item}
    </option>
  ));
}

function ChoiceControl({ spec, value, onPatch }: ControlProps) {
  const current = value === null || value === undefined ? '' : String(value);
  return (
    <select
      className="mc-input"
      aria-label={spec.label}
      value={current}
      onChange={(event) => {
        const next = event.target.value;
        const parsed = next === '' ? null : spec.kind === 'tristate' ? next === 'true' : next;
        onPatch({ [spec.key]: parsed } as ModelPatch);
      }}
    >
      <option value="">默认</option>
      <ChoiceOptions kind={spec.kind} />
    </select>
  );
}

function BooleanControl({ spec, value, onPatch }: ControlProps) {
  return (
    <select
      className="mc-input"
      aria-label={spec.label}
      value={value === false ? 'false' : 'true'}
      onChange={(event) => onPatch({ [spec.key]: event.target.value === 'true' } as ModelPatch)}
    >
      <option value="true">开</option>
      <option value="false">关</option>
    </select>
  );
}

function Control({ spec, value, bound, onPatch }: ControlProps) {
  if (spec.kind === 'text' || spec.kind === 'provider' || spec.kind === 'model') {
    return <TextControl spec={spec} value={value} onPatch={onPatch} />;
  }
  if (spec.kind === 'auto') return <AutoControl spec={spec} value={value} onPatch={onPatch} />;
  if (spec.kind === 'effort' || spec.kind === 'tristate') {
    return <ChoiceControl spec={spec} value={value} onPatch={onPatch} />;
  }
  if (spec.kind === 'boolean') return <BooleanControl spec={spec} value={value} onPatch={onPatch} />;
  return (
    <NumInput
      ariaLabel={spec.label}
      value={typeof value === 'number' ? value : null}
      bound={bound}
      integer={spec.kind === 'int'}
      onChange={(next) => onPatch({ [spec.key]: next } as ModelPatch)}
    />
  );
}

export function FieldRow({
  spec,
  value,
  bound,
  source,
  dirty,
  layers,
  chainOpen,
  highlight,
  control,
  onToggleChain,
  onPatch,
  onReset,
  onFocusField,
}: FieldRowProps) {
  return (
    <div
      className={`mcd-row${dirty ? ' is-dirty' : ''}${highlight ? ' is-highlight' : ''}`}
      onFocusCapture={onFocusField}
      onClick={onFocusField}
    >
      <div className="mcd-row-head">
        <span className="mcd-row-label" id={`mcd-label-${spec.key}`}>
          {spec.label}
        </span>
        <span className="mcd-row-control">
          {control ?? <Control spec={spec} value={value} bound={bound} onPatch={onPatch} />}
        </span>
        {source ? (
          <button
            type="button"
            className="mcd-badge-btn"
            aria-expanded={chainOpen}
            aria-label={`${spec.label} 的来源`}
            title="查看这个值来自哪一层"
            onClick={onToggleChain}
          >
            <SourceBadge source={source} pending={dirty} />
            <span className="mcd-caret" aria-hidden="true">
              ▾
            </span>
          </button>
        ) : (
          <span />
        )}
        <button
          type="button"
          className="mcd-reset"
          aria-label={`重置${spec.label}为继承`}
          title="撤销本会话/草稿里的改动，回落到下层"
          hidden={!dirty}
          onClick={onReset}
        >
          ↺
        </button>
      </div>
      {spec.hint && <span className="mcd-row-hint">{spec.hint}</span>}
      {chainOpen && (
        <ul className="mcd-chain" aria-label={`${spec.label} 的来源链`}>
          {layers === null ? (
            <li className="mcd-chain-empty">正在读取各层…</li>
          ) : (
            layers.map((layer) => (
              <li key={layer.id} className={layer.values[spec.key] == null ? 'is-empty' : ''}>
                <span className="mcd-chain-label">
                  {layer.label}
                  {layer.writable ? '' : ' · 只读'}
                </span>
                <span className="mcd-chain-value mono">{show(layer.values[spec.key])}</span>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
