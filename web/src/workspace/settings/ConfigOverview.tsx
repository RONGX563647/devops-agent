import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchConfigTree } from '../../api/client';
import type { ConfigClass, ConfigTreeRow } from '../../types';

const CLASS_LABEL: Record<ConfigClass, string> = {
  runtime: '运行期',
  reviewed: '只读基线',
  build: '构建期',
  secret: '密钥',
  bootstrap: '启动参数',
  facts: '运行事实',
};

const SOURCE_LABEL: Record<string, string> = {
  default: '代码默认',
  yaml: 'yaml',
  db: '配置库',
  env: '环境变量',
  build: '构建期',
};

const STORAGE_LABEL: Record<string, string> = {
  'code-default': '代码',
  yaml: 'yaml 文件',
  'config.db': '配置库',
  env: '环境变量',
  repo: '仓库文件',
};

const HOT_LABEL: Record<string, string> = {
  immediate: '立即',
  next_turn: '下一轮',
  restart: '重启',
  build: '构建期',
};

function classOf(row: ConfigTreeRow): ConfigClass {
  return (row.class || 'runtime') as ConfigClass;
}

function renderValue(row: ConfigTreeRow): string {
  if (row.secret) return '******';
  if (row.value === null || row.value === undefined) return '—';
  if (typeof row.value === 'object') return JSON.stringify(row.value);
  return String(row.value);
}

type Filter = ConfigClass | '';

export function ConfigOverview() {
  const query = useQuery({ queryKey: ['config', 'tree'], queryFn: fetchConfigTree });
  const [filter, setFilter] = useState<Filter>('');
  const [keyword, setKeyword] = useState('');

  const rows = useMemo(() => {
    const all = query.data?.rows ?? [];
    const needle = keyword.trim().toLowerCase();
    return all.filter((row) => {
      if (filter && classOf(row) !== filter) return false;
      if (!needle) return true;
      return row.key.toLowerCase().includes(needle);
    });
  }, [query.data, filter, keyword]);

  const counts = query.data?.by_class ?? {};
  const warnings = query.data?.warnings ?? [];

  if (query.isError) {
    return <p className="error-text">读取配置总览失败：后端可能还是旧版本，刷新重试。</p>;
  }
  if (query.isLoading) {
    return <p className="hint">正在读取配置总览…</p>;
  }

  return (
    <div className="cfg-editor">
      <div className="cfg-toolbar">
        <label className="cfg-search">
          <span className="sr-only">按配置键搜索</span>
          <input
            type="search"
            placeholder="搜索配置键，例如 sandbox.mode"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
        </label>
        <div className="cfg-tree-list" role="group" aria-label="按分类筛选">
          <FilterButton active={filter === ''} onClick={() => setFilter('')}>
            全部 {Object.values(counts).reduce((sum, n) => sum + n, 0)}
          </FilterButton>
          {(Object.keys(CLASS_LABEL) as ConfigClass[])
            .filter((item) => counts[item])
            .map((item) => (
              <FilterButton
                key={item}
                active={filter === item}
                onClick={() => setFilter(item)}
              >
                {CLASS_LABEL[item]} {counts[item]}
              </FilterButton>
            ))}
        </div>
      </div>

      {warnings.length > 0 && (
        <ul className="cfg-warnings">
          {warnings.map((item) => (
            <li key={`${item.kind}:${item.key ?? item.name}`}>
              {item.kind === 'invalid_env'
                ? `环境变量 ${item.name} 的值不合法`
                : `${item.key}：${item.note ?? '代码默认已升级但旧覆盖仍生效'}`}
            </li>
          ))}
        </ul>
      )}

      <div
        className="cfg-table-wrapper"
        role="region"
        aria-labelledby="cfg-overview-caption"
        tabIndex={0}
      >
        <table className="cfg-table">
          <caption id="cfg-overview-caption" className="sr-only">
            全部生效配置键的值、来源、存储位置与生效时机
          </caption>
          <thead>
            <tr>
              <th scope="col">配置键</th>
              <th scope="col">当前值</th>
              <th scope="col">来源</th>
              <th scope="col">分类</th>
              <th scope="col">存储</th>
              <th scope="col">生效</th>
              <th scope="col">可写</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className={row.drifted ? 'is-drifted' : undefined}>
                <th scope="row" className="mono">
                  {row.key}
                  {row.drifted && <span className="cfg-drift-flag"> 默认已升级</span>}
                </th>
                <td className="mono" data-label="当前值">
                  {renderValue(row)}
                </td>
                <td data-label="来源">{SOURCE_LABEL[row.source] ?? row.source}</td>
                <td data-label="分类">{CLASS_LABEL[classOf(row)]}</td>
                <td data-label="存储">{STORAGE_LABEL[row.storage] ?? row.storage}</td>
                <td data-label="生效">{HOT_LABEL[row.hot] ?? row.hot}</td>
                <td data-label="可写">{row.writable ? '是' : '否'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="hint">没有匹配的配置键。</p>}
    </div>
  );
}

function FilterButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      className={`cfg-tree-item${active ? ' is-active' : ''}`}
      aria-pressed={active}
      onClick={onClick}
    >
      <span className="cfg-tree-meta">{children}</span>
    </button>
  );
}
