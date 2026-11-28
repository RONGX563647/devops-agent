// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clearPending,
  LAST_WORKSPACE_KEY,
  PENDING_SESSION_KEY,
  peekPending,
  readLastWorkspace,
  stashPending,
  takePending,
  writeLastWorkspace,
} from './handoff';

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

describe('last workspace', () => {
  it('读写最近使用的工作区', () => {
    expect(readLastWorkspace()).toBeNull();
    writeLastWorkspace('ws_1');
    expect(localStorage.getItem(LAST_WORKSPACE_KEY)).toBe('ws_1');
    expect(readLastWorkspace()).toBe('ws_1');
  });

  it('localStorage 抛错时静默回落', () => {
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    expect(readLastWorkspace()).toBeNull();
    get.mockRestore();
  });
});

describe('pending session', () => {
  it('stash 后 peek 不消费，take 才清除', () => {
    stashPending({ workspaceId: 'ws_1', message: '你好', at: Date.now() });
    expect(peekPending()?.message).toBe('你好');
    expect(sessionStorage.getItem(PENDING_SESSION_KEY)).not.toBeNull();
    expect(takePending()?.workspaceId).toBe('ws_1');
    expect(sessionStorage.getItem(PENDING_SESSION_KEY)).toBeNull();
  });

  it('超过 5 分钟的草稿不再恢复', () => {
    stashPending({ workspaceId: 'ws_1', message: '旧消息', at: Date.now() - 6 * 60 * 1000 });
    expect(peekPending()).toBeNull();
    expect(takePending()).toBeNull();
  });

  it('clearPending 幂等', () => {
    stashPending({ workspaceId: 'ws_1', message: '你好', at: Date.now() });
    clearPending();
    clearPending();
    expect(peekPending()).toBeNull();
  });
});
