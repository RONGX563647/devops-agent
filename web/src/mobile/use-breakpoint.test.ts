// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useMediaQuery } from './use-breakpoint';

function mockMatch(initial: boolean) {
  const listeners = new Set<() => void>();
  const media = {
    matches: initial,
    addEventListener: (_: string, cb: () => void) => listeners.add(cb),
    removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
  };
  vi.stubGlobal('matchMedia', vi.fn(() => media));
  return {
    set(matches: boolean) {
      media.matches = matches;
      listeners.forEach((cb) => cb());
    },
  };
}

describe('useMediaQuery', () => {
  it('初始值与 media 匹配一致', () => {
    mockMatch(true);
    const { result } = renderHook(() => useMediaQuery('(max-width: 767px)'));
    expect(result.current).toBe(true);
  });

  it('跟随 media change 事件更新', async () => {
    const control = mockMatch(false);
    const { result } = renderHook(() => useMediaQuery('(max-width: 767px)'));
    expect(result.current).toBe(false);
    control.set(true);
    await vi.waitFor(() => expect(result.current).toBe(true));
  });
});
