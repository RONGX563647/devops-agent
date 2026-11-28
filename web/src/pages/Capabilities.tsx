/** 「能力」tab 容器：二级导航 + 列表 + 常驻详情（SPEC-0024 §5.2）。
 *
 * 计数只来自一次全量列表；MCP / 技能分区再按 kind 拉自己的列表，
 * 让 `['capabilities', kind]` 的缓存能独立失效。
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import '../workspace/capabilities/capabilities.css';
import type { ToolSchema } from '../api/client';
import { fetchCapabilities } from '../api/capabilities';
import { getJson } from '../api/http';
import type { CapabilityItem, CapabilityKind } from '../types/capability';
import { CapabilityDetail } from '../workspace/capabilities/CapabilityDetail';
import { LinkImport } from '../workspace/capabilities/LinkImport';
import { McpForm } from '../workspace/capabilities/McpForm';
import { McpList } from '../workspace/capabilities/McpList';
import { Overview } from '../workspace/capabilities/Overview';
import { SkillList } from '../workspace/capabilities/SkillList';
import { ToolInventory } from '../workspace/capabilities/ToolInventory';

type Section = 'overview' | 'tools' | 'mcp' | 'skill';

const SECTIONS: { key: Section; label: string }[] = [
  { key: 'overview', label: '概览' },
  { key: 'tools', label: '工具' },
  { key: 'mcp', label: 'MCP' },
  { key: 'skill', label: '技能' },
];

export function Capabilities() {
  const queryClient = useQueryClient();
  const [section, setSection] = useState<Section>('overview');
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<CapabilityItem | 'new' | null>(null);

  const all = useQuery({
    queryKey: ['capabilities', 'all'],
    queryFn: () => fetchCapabilities(),
    staleTime: 15_000,
    retry: 0,
  });
  const tools = useQuery({
    queryKey: ['capabilities', 'tool-schema'],
    queryFn: () => getJson<ToolSchema[]>('/api/tools/schema'),
    staleTime: 60_000,
    retry: 0,
  });

  const listKind: CapabilityKind | null =
    section === 'mcp' ? 'mcp' : section === 'skill' ? 'skill' : null;
  const list = useQuery({
    queryKey: ['capabilities', listKind ?? 'none'],
    queryFn: () => fetchCapabilities(listKind ?? undefined),
    enabled: listKind !== null,
    retry: 0,
  });

  const items = all.data?.items ?? [];
  const mcpCount = items.filter((item) => item.kind === 'mcp').length;
  const skillCount = items.filter((item) => item.kind === 'skill').length;
  const enabled = items.filter((item) => item.enabled).length;
  const showSide = section === 'mcp' || section === 'skill';

  /** 所有写入后同时失效列表、详情与 effective，避免三个视图各说各话。 */
  async function refresh(): Promise<void> {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['capabilities'] }),
      queryClient.invalidateQueries({ queryKey: ['capability'] }),
    ]);
  }

  function openSection(next: Section) {
    setSection(next);
    setEditing(null);
  }

  function saved(item: CapabilityItem) {
    setEditing(null);
    setSelected(item.id);
    void refresh();
  }

  function deleted() {
    setSelected(null);
    setEditing(null);
    void refresh();
  }

  return (
    <div className={`cap-page${showSide ? '' : ' is-single'}`}>
      <nav className="cap-nav" aria-label="能力分区">
        <h2 className="cap-nav-title">能力</h2>
        {SECTIONS.map((entry) => (
          <button
            type="button"
            key={entry.key}
            className={`cap-nav-item${section === entry.key ? ' is-active' : ''}`}
            aria-current={section === entry.key ? 'page' : undefined}
            onClick={() => openSection(entry.key)}
          >
            <span>{entry.label}</span>
            <span className="cap-nav-count">
              {entry.key === 'tools'
                ? (tools.data?.length ?? 0)
                : entry.key === 'mcp'
                  ? mcpCount
                  : entry.key === 'skill'
                    ? skillCount
                    : items.length}
            </span>
          </button>
        ))}
        <p className="cap-nav-summary">
          启用 {enabled} / {items.length}
        </p>
      </nav>

      <div className="cap-main">
        <LinkImport onImported={refresh} />
        {section === 'overview' && <Overview items={items} />}
        {section === 'tools' && (
          <ToolInventory
            schemas={tools.data ?? []}
            loading={tools.isLoading}
            error={tools.isError}
          />
        )}
        {section === 'mcp' && (
          <McpList
            items={list.data?.items ?? []}
            selectedId={selected}
            loading={list.isLoading}
            error={list.isError}
            onSelect={(id) => {
              setSelected(id);
              setEditing(null);
            }}
            onCreate={() => setEditing('new')}
            onChanged={refresh}
          />
        )}
        {section === 'skill' && (
          <SkillList
            items={list.data?.items ?? []}
            selectedId={selected}
            loading={list.isLoading}
            error={list.isError}
            onSelect={(id) => {
              setSelected(id);
              setEditing(null);
            }}
            onImported={refresh}
          />
        )}
      </div>

      {showSide && (
        <aside className="cap-side">
          {editing ? (
            <McpForm
              key={editing === 'new' ? 'new' : editing.id}
              initial={editing === 'new' ? null : editing}
              onSaved={saved}
              onCancel={() => setEditing(null)}
            />
          ) : selected ? (
            <CapabilityDetail
              id={selected}
              onEdit={(item) => setEditing(item)}
              onDeleted={deleted}
              onChanged={refresh}
            />
          ) : (
            <p className="muted">选择左侧条目查看详情。</p>
          )}
        </aside>
      )}
    </div>
  );
}
