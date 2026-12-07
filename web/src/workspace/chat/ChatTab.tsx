import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchHealth, fetchModelConfig, switchSessionPermission } from '../../api/client';
import type {
  Attachment,
  ChatMessage,
  ConfirmScope,
  PermissionKey,
  WorkspaceSummary,
} from '../../types';
import { Skeleton } from '../../components/Skeleton';
import { attachMeta } from './attachments';
import { ChatEmptyState } from './EmptyState';
import { ExecutionStatus } from '../ExecutionStatus';
import { GearIcon, GitHubIcon, GlobeIcon, PaperclipIcon, SendIcon } from './icons';
import { AssistantMessage } from './Message';
import { ModelPicker } from './ModelPicker';
import { extractLinks } from '../links';
import { PermissionCard } from '../PermissionCard';
import { PermissionPicker } from '../PermissionPicker';
import { SearchToggle } from './SearchToggle';
import { confirm, refreshPending, send, setPermission, stop } from '../store/actions';
import { useSession } from '../store/state';
import { CompressionTimeline, ContextRing } from '../ContextRing';
import { TraceRail } from '../TraceRail';
import { turnsFromMessages } from '../traceData/build';
import { useAttachments } from './useAttachments';

export { attachMeta, formatSize } from './attachments';
export { formatClock } from '../time';
interface Props {
  session: string;
  workspace?: string | null;
  needsWorkspace?: boolean;
  workspaces?: WorkspaceSummary[];
  workspacesLoading?: boolean;
  workspacesUnavailable?: boolean;
  onPickWorkspace?: (workspaceId: string) => void;
  autoFocus?: boolean;
  initialInput?: string;
  onFirstSend?: () => void;
  onOpenTrace?: () => void;
}

/** 距底小于该像素值时视为"用户还在底部"，可以继续吸底。 */
export const STICK_THRESHOLD = 80;

/** 判断是否应自动吸底：上翻读历史时不能把视口强行拽回底部。 */
export function shouldStickToBottom(
  scrollHeight: number,
  scrollTop: number,
  clientHeight: number,
  threshold: number = STICK_THRESHOLD,
): boolean {
  return scrollHeight - scrollTop - clientHeight < threshold;
}

export function ChatTab({
  session,
  workspace = null,
  needsWorkspace = false,
  workspaces = [],
  workspacesLoading = false,
  workspacesUnavailable = false,
  onPickWorkspace,
  autoFocus = false,
  initialInput = '',
  onFirstSend,
  onOpenTrace,
}: Props) {
  const view = useSession(session);
  const health = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    staleTime: 60_000,
    retry: 1,
  });
  const degraded = health.data?.runtime?.kind === 'echo';
  const modelConfig = useQuery({
    queryKey: ['model-config', session],
    queryFn: () => fetchModelConfig(session),
    staleTime: 30_000,
    retry: 1,
  });
  const overrideCount = Object.keys(modelConfig.data?.overrides ?? {}).length;
  const [input, setInput] = useState(initialInput);
  const [webSearch, setWebSearch] = useState(false);
  const [permNotice, setPermNotice] = useState('');
  const { files, ready, fileInputRef, addFiles, removeFile, clear } = useAttachments();
  const [activeId, setActiveId] = useState('');
  const [atBottom, setAtBottom] = useState(true);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickRef = useRef(true);
  const composingRef = useRef(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const messages = view.messages;
  const turns = useMemo(() => turnsFromMessages(messages), [messages]);
  const links = useMemo(() => extractLinks(input), [input]);
  const last = messages[messages.length - 1];
  const lastText = last?.text ?? '';

  function handleScroll() {
    const el = scrollRef.current;
    if (!el) return;
    stickRef.current = shouldStickToBottom(el.scrollHeight, el.scrollTop, el.clientHeight);
    setAtBottom(stickRef.current);
    syncActiveTurn();
  }

  function syncActiveTurn() {
    const el = scrollRef.current;
    if (!el || turns.length === 0) return;
    const anchor = el.getBoundingClientRect().top + 72;
    let current = turns[0].id;
    for (const turn of turns) {
      const node = document.getElementById(`msg-${turn.id}`);
      if (!node) continue;
      if (node.getBoundingClientRect().top <= anchor) current = turn.id;
      else break;
    }
    setActiveId(current);
  }

  useEffect(() => {
    const el = scrollRef.current;
    if (!el || !stickRef.current) return;
    el.scrollTop = el.scrollHeight;
    setAtBottom(true);
  }, [lastText, messages.length]);

  useEffect(() => {
    syncActiveTurn();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session, turns.length]);

  useEffect(() => {
    void refreshPending(session);
  }, [session]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [input]);

  function run(text: string, attachments: Attachment[] = []) {
    const value = text.trim();
    if (needsWorkspace) return;
    if ((!value && attachments.length === 0) || view.running || view.awaiting) return;
    onFirstSend?.();
    send(session, value, attachments, view.permission, webSearch, workspace);
  }

  function decide(scope: ConfirmScope | 'reject') {
    const awaiting = view.awaiting;
    if (!awaiting || awaiting.calls.length === 0) return;
    confirm(
      session,
      awaiting.calls.map((call) => ({
        tool_call_id: call.tool_call_id,
        confirmed: scope !== 'reject',
        scope: scope === 'reject' ? 'once' : scope,
      })),
    );
  }

  async function changePermission(key: PermissionKey) {
    const previous = view.permission;
    setPermission(session, key);
    setPermNotice('切档中…');
    try {
      const result = await switchSessionPermission(session, key, webSearch);
      setPermNotice(
        result.applied
          ? '已生效：本轮后续工具调用与模型请求按新档位'
          : '下一轮发送按新档位（当前没有活跃会话）',
      );
    } catch (error) {
      setPermission(session, previous);
      setPermNotice(error instanceof Error ? error.message : '切档失败');
    }
  }

  function submit() {
    if ((!input.trim() && ready.length === 0) || view.running || view.awaiting) return;
    const text = input;
    setInput('');
    clear();
    run(text, ready);
  }

  function retry(message: ChatMessage) {
    if (view.running) return;
    const index = messages.findIndex((item) => item.id === message.id);
    const asked = messages[index - 1];
    if (!asked || asked.role !== 'user') return;
    run(asked.text);
  }

  function locate(turnId: string) {
    const node = document.getElementById(`msg-${turnId}`);
    node?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    setActiveId(turnId);
  }

  function jumpToLatest() {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    stickRef.current = true;
    setAtBottom(true);
  }

  const empty = messages.length === 0;
  const canSend =
    !needsWorkspace &&
    (Boolean(input.trim()) || ready.length > 0) &&
    !view.running &&
    !view.awaiting;

  return (
    <div className="chat-wrap">
      <ExecutionStatus />
      {degraded && (
        <div className="runtime-banner" role="status">
          <span className="runtime-banner-tag mono">Echo</span>
          <span className="runtime-banner-text">
            {health.data?.runtime?.notice || '未配置模型凭据，当前回复只是回显输入'}
          </span>
        </div>
      )}
      <div
        className={`chat-scroll${empty ? ' is-empty' : ''}`}
        ref={scrollRef}
        onScroll={handleScroll}
      >
        <div className="chat-thread">
          {view.loading && <Skeleton lines={3} />}
          {messages.map((m) => {
            if (m.role === 'user') {
              return (
                <div className="chat-msg user" id={`msg-${m.id}`} key={m.id}>
                  <div className="chat-bubble">
                    {m.text && <span className="chat-bubble-text">{m.text}</span>}
                    {m.attachments && m.attachments.length > 0 && (
                      <span className="chat-attachments">
                        {m.attachments.map((item) => (
                          <span className="attach-tag" key={item.id} title={item.name}>
                            {item.name}
                          </span>
                        ))}
                      </span>
                    )}
                  </div>
                </div>
              );
            }
            return (
              <AssistantMessage
                key={m.id}
                message={m}
                live={view.running && m.id === last?.id}
                onRetry={retry}
              />
            );
          })}
          {empty && !view.loading && (
            <ChatEmptyState
              needsWorkspace={needsWorkspace}
              workspaces={workspaces}
              workspacesLoading={workspacesLoading}
              workspacesUnavailable={workspacesUnavailable}
              onPickWorkspace={onPickWorkspace}
              onAsk={run}
            />
          )}
        </div>
      </div>
      {view.awaiting && view.awaiting.calls.length > 0 && (
        <div className="confirm-dock">
          <PermissionCard
            calls={view.awaiting.calls}
            expiresAt={view.awaiting.expiresAt}
            busy={view.running}
            onDecide={decide}
          />
        </div>
      )}
      <TraceRail
        turns={turns}
        activeId={activeId}
        streaming={view.running}
        onLocate={(turn) => locate(turn.id)}
        onOpenTrace={onOpenTrace}
      />
      <CompressionTimeline records={view.compressions} />
      <div className="chat-composer">
        {!atBottom && !empty && (
          <button type="button" className="chat-jump" onClick={jumpToLatest}>
            回到最新 ↓
          </button>
        )}
        <div className="chat-compose">
          {files.length > 0 && (
            <div className="attach-row">
              {files.map((item) => (
                <span
                  className={`attach-chip${item.status === 'error' ? ' is-error' : ''}`}
                  key={item.key}
                  title={item.problem || item.preview || item.name}
                >
                  <span className="attach-name">{item.name}</span>
                  <span className="attach-meta mono">{attachMeta(item)}</span>
                  <button
                    className="attach-remove"
                    aria-label={`移除 ${item.name}`}
                    onClick={() => removeFile(item.key)}
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          {links.length > 0 && (
            <div className="link-row" role="group" aria-label="消息中的链接">
              {links.map((link) => (
                <a
                  key={link.url}
                  className={`link-chip${link.kind === 'github' ? ' is-github' : ''}`}
                  href={link.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  title={link.url}
                >
                  {link.kind === 'github' ? <GitHubIcon /> : <GlobeIcon />}
                  <span className="link-label">{link.label}</span>
                </a>
              ))}
            </div>
          )}
          <textarea
            ref={textareaRef}
            aria-label="用户输入"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onCompositionStart={() => {
              composingRef.current = true;
            }}
            onCompositionEnd={() => {
              composingRef.current = false;
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !composingRef.current && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={needsWorkspace ? '先选择一个工作区…' : '给 DevOps Agent 发消息…'}
            disabled={needsWorkspace}
            autoFocus={autoFocus}
            rows={1}
          />
          <div className="composer-bar">
            <PermissionPicker current={view.permission} onChange={changePermission} />
            <ModelPicker
              session={session}
              config={modelConfig.data}
              onChanged={() => void modelConfig.refetch()}
            />
            <Link className="mc-gear" to="/?tab=settings&section=model" aria-label="模型参数" title="模型参数：窗口、采样、重试">
              <GearIcon />
            </Link>
            <SearchToggle
              on={webSearch}
              running={view.running}
              onToggle={() => setWebSearch((value) => !value)}
            />
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="attach-input"
              aria-label="选择要上传的文件"
              onChange={(e) => {
                addFiles(e.target.files);
                e.target.value = '';
              }}
            />
            <button
              className="attach-btn"
              aria-label="添加文件"
              title="添加文件（本地解析后随消息一起发送）"
              onClick={() => fileInputRef.current?.click()}
            >
              <PaperclipIcon />
            </button>
            <span className="composer-hint" aria-live="polite">
              {permNotice ||
                (view.awaiting
                  ? '等待你确认下方卡片'
                  : view.running
                    ? '生成中，仍可切档；停止后可发送新消息'
                    : 'Enter 发送 · Shift+Enter 换行')}
            </span>
            <ContextRing
              tokens={view.contextTokens}
              threshold={view.contextThreshold}
              contextSize={view.contextSize}
              busy={view.compressions.some((item) => item.state === 'running')}
            />
            {view.running && (
              <button className="send-btn stop" onClick={() => stop(session)}>
                停止
              </button>
            )}
            <button
              className={`send-btn${canSend ? ' ready' : ''}`}
              aria-label="发送"
              onClick={submit}
              disabled={!canSend}
            >
              <SendIcon />
            </button>
          </div>
        </div>
        <div className="chat-meta">
          <span>{view.eventCount} 帧事件</span>
          <span>
            {view.inputTokens} in / {view.outputTokens} out
          </span>
          {view.modelName && <span className="mono">{view.modelName}</span>}
          {overrideCount > 0 && (
            <span className="chat-meta-override" title="本会话有模型参数覆盖，点齿轮可查看">
              参数已改 {overrideCount}
            </span>
          )}
          {view.runId !== null && <span>run #{view.runId}</span>}
        </div>
      </div>
    </div>
  );
}
