import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/http';
import { failureOf, isTransient } from './sidebar-failure';

describe('failureOf', () => {
  it.each([404, 405, 501])('把 HTTP %i 判成「后端没有这个接口」', (status) => {
    const failure = failureOf(new ApiError('请求失败', status, null));
    expect(failure.kind).toBe('missing');
    expect(failure.status).toBe(status);
    expect(failure.text).toContain(`HTTP ${status}`);
  });

  it('5xx 是后端的问题，不是接口不存在', () => {
    const failure = failureOf(new ApiError('请求失败', 500, null));
    expect(failure.kind).toBe('server');
    expect(failure.text).toContain('HTTP 500');
  });

  it('代理自己拼的 5xx 是「后端没连上」，不是后端的 5xx', () => {
    // 开发期 vite 代理在后端没起时回 500 + HTML；报成「后端返回 500」会让人白翻日志。
    const failure = failureOf(new ApiError('请求失败', 500, { upstream: 'gateway' }));
    expect(failure.kind).toBe('offline');
    expect(failure.text).toMatch(/后端没连上/);
    expect(isTransient(failure)).toBe(true);
  });

  it('网关的 404 不当作「接口不存在」——那仍是这份代码的判断对象', () => {
    const failure = failureOf(new ApiError('请求失败', 404, { upstream: 'gateway' }));
    expect(failure.kind).toBe('missing');
  });

  it('4xx 里除「路由不存在」外都算未知，不当成降级信号', () => {
    expect(failureOf(new ApiError('请求失败', 400, null)).kind).toBe('unknown');
    expect(failureOf(new ApiError('请求失败', 403, null)).kind).toBe('unknown');
  });

  it('fetch 自身失败（后端没起）没有状态码，判成连不上', () => {
    const failure = failureOf(new TypeError('Failed to fetch'));
    expect(failure.kind).toBe('offline');
    expect(failure.status).toBeNull();
    expect(failure.text).toMatch(/连不上后端/);
  });

  it('响应体不是 JSON 时指向代理，而不是后端逻辑', () => {
    const failure = failureOf(new SyntaxError('Unexpected token <'));
    expect(failure.kind).toBe('unknown');
    expect(failure.text).toMatch(/代理/);
  });

  it('其余异常保留原始 message，不吞掉线索', () => {
    expect(failureOf(new Error('boom')).text).toBe('boom');
    expect(failureOf('weird').text).toBe('weird');
  });
});

describe('isTransient', () => {
  it('只有「等一会儿会好」的两类值得重试', () => {
    expect(isTransient(failureOf(new TypeError('Failed to fetch')))).toBe(true);
    expect(isTransient(failureOf(new ApiError('请求失败', 503, null)))).toBe(true);
    expect(isTransient(failureOf(new ApiError('请求失败', 404, null)))).toBe(false);
    expect(isTransient(failureOf(new ApiError('请求失败', 400, null)))).toBe(false);
  });
});
