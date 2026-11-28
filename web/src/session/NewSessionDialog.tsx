/** 新建会话命令面板：选工作区 → 输首条消息 → 回车开聊。
 *
 * 只有两个步骤，且第二步回车即发送。会话仍由首轮 /run/stream 创建，
 * 面板只负责把 workspaceId + message 交给聊天页（router state）。
 */
/* eslint-disable react-hooks/set-state-in-effect --
 * 打开/预选是外部事件驱动的重置，挂载后同步一次，已用 ref 防重。 */
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, CornerDownLeft, FolderGit2, Search } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { fetchWorkspaces } from '../api/client';
import type { WorkspaceSummary } from '../types';
import { cn } from '../lib/utils';
import { Badge } from '../ui/badge';
import { Button } from '../ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog';
import { Input, Textarea } from '../ui/input';
import { Skeleton } from '../ui/skeleton';
import { readLastWorkspace, stashPending, writeLastWorkspace, type SessionHandoff } from './handoff';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 从工作区卡片/详情进入时预选，跳过第一步。 */
  preselect?: string;
}

function shortPath(path: string): string {
  const parts = path.split(/[\\/]+/).filter(Boolean);
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`;
}

export function NewSessionDialog({ open, onOpenChange, preselect }: Props) {
  const navigate = useNavigate();
  const [step, setStep] = useState<'workspace' | 'compose'>('workspace');
  const [workspaceId, setWorkspaceId] = useState<string>('');
  const [query, setQuery] = useState('');
  const [message, setMessage] = useState('');
  const [active, setActive] = useState(0);
  const [discarding, setDiscarding] = useState(false);
  const submittedRef = useRef(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const list = useQuery({
    queryKey: ['workspaces'],
    queryFn: () => fetchWorkspaces(),
    enabled: open,
    retry: 0,
  });
  const items = (list.data?.items ?? []).filter((item) => item.status === 'active');
  const needle = query.trim().toLowerCase();
  const shown = needle
    ? items.filter((item) =>
        [item.name, item.root_path, item.remote_url].some((value) =>
          value.toLowerCase().includes(needle),
        ),
      )
    : items;

  const selected = items.find((item) => item.id === workspaceId);

  // 每次打开都从干净状态开始；预选工作区时直接进第二步。
  useEffect(() => {
    if (!open) return;
    submittedRef.current = false;
    setQuery('');
    setMessage('');
    setDiscarding(false);
    setActive(0);
    const wanted = preselect ?? readLastWorkspace();
    if (wanted) setWorkspaceId(wanted);
    setStep(preselect ? 'compose' : 'workspace');
  }, [open, preselect]);

  // 预选 id 可能已经归档/删除：数据回来后再校正。
  useEffect(() => {
    if (!open || step !== 'compose' || list.isLoading) return;
    if (workspaceId && !items.some((item) => item.id === workspaceId)) {
      setStep('workspace');
      setWorkspaceId('');
    }
  }, [open, step, list.isLoading, items, workspaceId]);

  useEffect(() => {
    if (step === 'compose') textareaRef.current?.focus();
  }, [step]);

  function choose(item: WorkspaceSummary) {
    if (item.status !== 'active') return;
    setWorkspaceId(item.id);
    setStep('compose');
    writeLastWorkspace(item.id);
  }

  function submit() {
    const text = message.trim();
    if (!text || !workspaceId || submittedRef.current) return;
    submittedRef.current = true;
    writeLastWorkspace(workspaceId);
    stashPending({ workspaceId, message: text, at: Date.now() });
    const handoff: SessionHandoff = { workspaceId, message: text, nonce: Date.now() };
    onOpenChange(false);
    navigate('/', { state: handoff });
  }

  function requestClose() {
    if (message.trim() && !discarding) {
      setDiscarding(true);
      return;
    }
    onOpenChange(false);
  }

  function onSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, shown.length - 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const item = shown[active];
      if (item) choose(item);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : requestClose())}>
      <DialogContent
        className="p-0"
        hideClose
        onEscapeKeyDown={(event) => {
          if (message.trim() && !discarding) {
            event.preventDefault();
            setDiscarding(true);
          }
        }}
        onPointerDownOutside={(event) => {
          if (message.trim() && !discarding) {
            event.preventDefault();
            setDiscarding(true);
          }
        }}
      >
        <DialogHeader className="border-b border-[var(--line)] pb-3">
          <DialogTitle>新建会话</DialogTitle>
          <DialogDescription>
            {step === 'workspace'
              ? '先选一个工作区：会话在它的代码库里执行，长期记忆也归它。'
              : '输入第一条消息，回车立即发送。'}
          </DialogDescription>
        </DialogHeader>

        {step === 'workspace' ? (
          <div className="flex flex-col">
            <div className="relative px-4 pt-3">
              <Search
                size={14}
                className="pointer-events-none absolute left-7 top-6 text-[var(--ink-muted)]"
              />
              <Input
                autoFocus
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setActive(0);
                }}
                onKeyDown={onSearchKeyDown}
                placeholder="搜索名称、路径或远端地址"
                aria-label="搜索工作区"
                className="pl-8"
              />
            </div>

            <div className="max-h-[320px] overflow-y-auto p-2" role="listbox" aria-label="工作区">
              {list.isLoading ? (
                <div className="space-y-2 p-2">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : null}
              {list.isError ? (
                <div className="p-4 text-[13px] text-[var(--danger-ink)]">
                  工作区列表加载失败。
                  <Button variant="link" size="sm" onClick={() => void list.refetch()}>
                    重试
                  </Button>
                </div>
              ) : null}
              {!list.isLoading && !list.isError && items.length === 0 ? (
                <div className="flex flex-col items-start gap-2 p-4">
                  <p className="text-[13px] text-[var(--ink-soft)]">还没有工作区。</p>
                  <Button
                    size="sm"
                    onClick={() => {
                      onOpenChange(false);
                      navigate('/workspaces');
                    }}
                  >
                    去创建工作区
                  </Button>
                </div>
              ) : null}
              {!list.isLoading && items.length > 0 && shown.length === 0 ? (
                <p className="p-4 text-[13px] text-[var(--ink-muted)]">没有匹配的工作区。</p>
              ) : null}
              {shown.map((item, index) => (
                <button
                  key={item.id}
                  type="button"
                  role="option"
                  aria-selected={index === active}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-[var(--radius-sm)] px-3 py-2 text-left',
                    index === active ? 'bg-[var(--surface-hover)]' : 'hover:bg-[var(--surface-hover)]',
                  )}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => choose(item)}
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--surface-muted)] text-[var(--ink-soft)]">
                    <FolderGit2 size={15} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium text-[var(--ink)]">
                      {item.name}
                    </span>
                    <span className="block truncate text-[11px] text-[var(--ink-muted)]">
                      {shortPath(item.root_path)}
                      {item.branch ? ` · ${item.branch}` : ''}
                    </span>
                  </span>
                  <span className="shrink-0 text-[11px] text-[var(--ink-muted)]">
                    {item.session_count ?? 0} 个会话
                  </span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-3 px-4 pb-4 pt-3">
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="sm" onClick={() => setStep('workspace')}>
                <ArrowLeft size={14} />
                更换
              </Button>
              <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-[var(--ink)]">
                {selected?.name ?? '已选工作区'}
              </span>
              {selected?.branch ? <Badge tone="neutral">{selected.branch}</Badge> : null}
            </div>

            <Textarea
              ref={textareaRef}
              rows={4}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  submit();
                }
              }}
              placeholder="例如：先读 README，告诉我这个项目怎么跑起来"
              aria-label="第一条消息"
            />

            {discarding ? (
              <div
                role="alert"
                className="flex items-center justify-between gap-3 rounded-[var(--radius-sm)] bg-[var(--warn-soft)] px-3 py-2 text-[12px] text-[var(--warn-ink)]"
              >
                <span>放弃这条消息？</span>
                <span className="flex gap-2">
                  <Button variant="ghost" size="sm" onClick={() => setDiscarding(false)}>
                    继续编辑
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={() => {
                      setMessage('');
                      onOpenChange(false);
                    }}
                  >
                    放弃
                  </Button>
                </span>
              </div>
            ) : null}

            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1 text-[11px] text-[var(--ink-muted)]">
                <CornerDownLeft size={12} />
                Enter 发送 · Shift+Enter 换行
              </span>
              <Button disabled={!message.trim() || !workspaceId} onClick={submit}>
                开始对话
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
