/** 技能列表：只负责浏览与选中；导入入口展开 SkillImport，导入后不自动启用。 */
import { useState } from 'react';
import type { CapabilityItem } from '../../types/capability';
import { PlacementBadge } from './PlacementBadge';
import { ProbeStatus } from './ProbeStatus';
import { SkillImport } from './SkillImport';

interface Props {
  items: CapabilityItem[];
  selectedId: string | null;
  loading?: boolean;
  error?: boolean;
  onSelect: (id: string) => void;
  onImported: () => void | Promise<void>;
}

export function SkillList({
  items,
  selectedId,
  loading = false,
  error = false,
  onSelect,
  onImported,
}: Props) {
  const [importing, setImporting] = useState(false);

  return (
    <section className="cap-section" aria-label="技能">
      <div className="cap-toolbar">
        <span className="cap-count">{items.length} 个技能</span>
        <button
          type="button"
          className="primary-btn cap-create"
          aria-expanded={importing}
          onClick={() => setImporting((open) => !open)}
        >
          {importing ? '收起导入' : '导入技能'}
        </button>
      </div>

      {importing && <SkillImport onImported={onImported} />}

      {loading && <p className="muted">正在读取技能列表…</p>}
      {error && <p className="error-text">技能列表读取失败。</p>}
      {!loading && !error && items.length === 0 && (
        <p className="muted">还没有导入技能。支持 zip 上传或服务器本地路径。</p>
      )}

      <ul className="cap-list">
        {items.map((item) => {
          const selected = item.id === selectedId;
          return (
            <li key={item.id} className={`cap-row${selected ? ' is-selected' : ''}`}>
              <button
                type="button"
                className="cap-row-main"
                aria-current={selected ? 'true' : undefined}
                onClick={() => onSelect(item.id)}
              >
                <span className="cap-row-name">{item.name}</span>
                <span className="cap-row-meta">
                  {item.builtin && <span className="cap-badge">内置</span>}
                  <PlacementBadge placement={item.placement} />
                  <ProbeStatus enabled={item.enabled} health={item.health} />
                  <span className="cap-row-tools">
                    {item.spec.file_manifest?.length ?? 0} 个文件
                  </span>
                  {item.spec.has_scripts && <span className="cap-badge is-warn">含脚本</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
